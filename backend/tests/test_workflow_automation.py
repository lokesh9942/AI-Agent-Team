"""Tests for Day 7 Intelligent Workflow Automation across all 4 workflow types."""

import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents import (  # noqa: E402
    AgentRole,
    InvalidWorkflowTypeError,
    MultiAgentOrchestrator,
    ResearchAgent,
    ResearchReport,
    ResearchSection,
    ReviewerAgent,
    ReviewReport,
    StageStatus,
    StudyNotes,
    StudySection,
    TaskType,
    TeamManagerAgent,
    TeamPlan,
    WorkflowType,
    WriterAgent,
    WritingStyle,
)
from app.api.dependencies import enforce_ai_rate_limit, get_current_user  # noqa: E402
from app.api.plan import PlanRequest, create_agent_plan  # noqa: E402
from app.api.workflow import WorkflowRequest, run_multi_agent_workflow  # noqa: E402
from app.core import AuthenticatedUser, RateLimitDecision  # noqa: E402
from app.core.config import Settings  # noqa: E402


def _sample_report(question: str = "What are Python generators?") -> ResearchReport:
    return ResearchReport(
        question=question,
        title="Understanding Python Generators",
        request_summary="Explains how Python generators yield values lazily to save memory.",
        sections=[
            ResearchSection(
                heading="How yield Works",
                key_points=[
                    "Functions using yield pause execution and resume on the next request.",
                    "Generators produce items one at a time instead of storing whole lists in memory.",
                ],
            ),
            ResearchSection(
                heading="Practical Use Cases",
                key_points=[
                    "Ideal for streaming large log files line by line.",
                    "Generator expressions offer compact lazy iteration syntax.",
                ],
            ),
        ],
        conclusion="Python generators simplify memory-efficient iteration over large sequences.",
        mode="gemini",
        model="gemini-4-hydrogen",
    )


class _MockResearchProvider:
    def __init__(self) -> None:
        self.calls = 0

    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        self.calls += 1
        return _sample_report(question=question)


class _SpyWriterProvider:
    def __init__(self) -> None:
        self.calls = 0

    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        self.calls += 1
        from app.agents.writer_agent import LocalWriterProvider

        return LocalWriterProvider().generate_study_notes(report, style=style, instructions=instructions)


class _SpyReviewerProvider:
    def __init__(self) -> None:
        self.calls = 0

    def generate_review(self, target: ResearchReport | StudyNotes, focus: str = "") -> ReviewReport:
        self.calls += 1
        from app.agents.reviewer_agent import LocalReviewerProvider

        return LocalReviewerProvider().generate_review(target, focus=focus)


class _FailingPlanner:
    def plan(self, question: str) -> TeamPlan:
        raise RuntimeError("Custom planner failed")


class _WeakWriterProvider:
    def __init__(self) -> None:
        self.calls = 0

    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        self.calls += 1
        return StudyNotes(
            question=report.question,
            title="Note",
            style=style,
            overview="Short.",
            sections=[
                StudySection(
                    heading="Misc",
                    summary="Short.",
                    key_points=["Too short"],
                    detailed_explanation="",
                )
            ],
            takeaways=[],
            conclusion="End.",
            markdown="# Note\n\nToo short.",
        )


class _FailingWriterProvider:
    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        raise RuntimeError("External writer service unavailable")


class _FailingReviewerProvider:
    def generate_review(self, target: ResearchReport | StudyNotes, focus: str = "") -> ReviewReport:
        raise RuntimeError("External reviewer service unavailable")


class _RevisionFailureWriterProvider:
    def __init__(self) -> None:
        self.calls = 0

    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        self.calls += 1
        if self.calls == 1:
            return _WeakWriterProvider().generate_study_notes(report, style=style, instructions=instructions)
        raise RuntimeError("Revision attempt failed")


class TestDay7WorkflowAutomation(unittest.TestCase):
    """Verify task classification, all 4 workflow types, progress tracking, and recovery."""

    def test_team_manager_classifies_all_four_task_and_workflow_types(self) -> None:
        manager = TeamManagerAgent()

        fact_plan = manager.create_plan("Find facts about Python generators")
        self.assertEqual(fact_plan.task_type, TaskType.FACT_LOOKUP)
        self.assertEqual(fact_plan.workflow_type, WorkflowType.RESEARCH_ONLY)
        self.assertEqual(fact_plan.selected_agents, [AgentRole.RESEARCH])
        self.assertEqual(len(fact_plan.workflow), 1)

        writing_plan = manager.create_plan("Create flashcards for cellular respiration")
        self.assertEqual(writing_plan.task_type, TaskType.STUDY_WRITING)
        self.assertEqual(writing_plan.workflow_type, WorkflowType.RESEARCH_AND_WRITING)
        self.assertEqual(writing_plan.selected_agents, [AgentRole.RESEARCH, AgentRole.WRITER])
        self.assertEqual(len(writing_plan.workflow), 2)

        guided_plan = manager.create_plan("Write and review a study guide on SQL joins")
        self.assertEqual(guided_plan.task_type, TaskType.GUIDED_STUDY)
        self.assertEqual(guided_plan.workflow_type, WorkflowType.RESEARCH_WRITING_REVIEW)
        self.assertEqual(
            guided_plan.selected_agents,
            [AgentRole.RESEARCH, AgentRole.WRITER, AgentRole.REVIEWER],
        )
        self.assertEqual(len(guided_plan.workflow), 3)

        full_plan = manager.create_plan("Full workflow: explain and polish notes on HTTP")
        self.assertEqual(full_plan.task_type, TaskType.COMPREHENSIVE_STUDY)
        self.assertEqual(full_plan.workflow_type, WorkflowType.FULL_MULTI_AGENT)
        self.assertEqual(
            full_plan.selected_agents,
            [AgentRole.RESEARCH, AgentRole.WRITER, AgentRole.REVIEWER],
        )
        self.assertEqual(len(full_plan.workflow), 3)

        with self.assertRaises(InvalidWorkflowTypeError):
            manager.create_plan("Explain HTTP", workflow_type="unknown_mode")

    def test_research_only_workflow_prevents_unnecessary_writer_and_reviewer_execution(self) -> None:
        research_spy = _MockResearchProvider()
        writer_spy = _SpyWriterProvider()
        reviewer_spy = _SpyReviewerProvider()
        orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=research_spy),
            writer_agent=WriterAgent(provider=writer_spy),
            reviewer_agent=ReviewerAgent(provider=reviewer_spy),
        )

        result = orchestrator.run_workflow("Research only: what are Python generators?")

        self.assertEqual(result.execution_status, "completed")
        self.assertEqual(result.workflow_type, WorkflowType.RESEARCH_ONLY)
        self.assertEqual(result.task_type, TaskType.FACT_LOOKUP)
        self.assertEqual(result.selected_agents, [AgentRole.RESEARCH])
        self.assertEqual(research_spy.calls, 1)
        self.assertEqual(writer_spy.calls, 0)
        self.assertEqual(reviewer_spy.calls, 0)

        self.assertIsNotNone(result.research_report)
        self.assertIsNone(result.study_notes)
        self.assertIsNone(result.review_report)
        self.assertIsNotNone(result.final_output)
        assert result.final_output is not None
        self.assertIsNone(result.final_output.quality_score)
        self.assertIn("# Understanding Python Generators", result.final_output.markdown)

        stage_map = {s.stage: s for s in result.stages}
        self.assertEqual(stage_map["team_manager"].status, StageStatus.COMPLETED)
        self.assertEqual(stage_map["research"].status, StageStatus.COMPLETED)
        self.assertEqual(stage_map["writer"].status, StageStatus.NOT_SELECTED)
        self.assertFalse(stage_map["writer"].selected)
        self.assertEqual(stage_map["reviewer"].status, StageStatus.NOT_SELECTED)
        self.assertFalse(stage_map["reviewer"].selected)

        assert result.progress is not None
        self.assertEqual(result.progress.total_selected_agents, 2)
        self.assertEqual(result.progress.completed_agents, 2)
        self.assertEqual(result.progress.not_selected_agents, 2)
        self.assertEqual(result.progress.percent_complete, 100)

    def test_research_and_writing_workflow_skips_reviewer_cleanly(self) -> None:
        research_spy = _MockResearchProvider()
        writer_spy = _SpyWriterProvider()
        reviewer_spy = _SpyReviewerProvider()
        orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=research_spy),
            writer_agent=WriterAgent(provider=writer_spy),
            reviewer_agent=ReviewerAgent(provider=reviewer_spy),
        )

        result = orchestrator.run_workflow("Create flashcards on Python generators")

        self.assertEqual(result.execution_status, "completed")
        self.assertEqual(result.workflow_type, WorkflowType.RESEARCH_AND_WRITING)
        self.assertEqual(research_spy.calls, 1)
        self.assertEqual(writer_spy.calls, 1)
        self.assertEqual(reviewer_spy.calls, 0)

        self.assertIsNotNone(result.research_report)
        self.assertIsNotNone(result.study_notes)
        self.assertIsNone(result.review_report)
        self.assertIsNotNone(result.final_output)

        stage_map = {s.stage: s for s in result.stages}
        self.assertEqual(stage_map["writer"].status, StageStatus.COMPLETED)
        self.assertEqual(stage_map["reviewer"].status, StageStatus.NOT_SELECTED)
        self.assertFalse(stage_map["reviewer"].selected)

        assert result.progress is not None
        self.assertEqual(result.progress.total_selected_agents, 3)
        self.assertEqual(result.progress.completed_agents, 3)
        self.assertEqual(result.progress.not_selected_agents, 1)
        self.assertEqual(result.progress.percent_complete, 100)

    def test_research_writing_review_skips_revision_loop_while_full_allows_revisions(self) -> None:
        weak_writer = _WeakWriterProvider()
        orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
            writer_agent=WriterAgent(provider=weak_writer),
        )

        single_pass = orchestrator.run_workflow(
            "What are Python generators?",
            workflow_type=WorkflowType.RESEARCH_WRITING_REVIEW,
            auto_revise=True,
            max_revisions=2,
        )
        self.assertEqual(single_pass.workflow_type, WorkflowType.RESEARCH_WRITING_REVIEW)
        self.assertFalse(single_pass.revision_triggered)
        self.assertEqual(single_pass.revisions_performed, 0)
        self.assertEqual(weak_writer.calls, 1)

        weak_writer.calls = 0
        full_pass = orchestrator.run_workflow(
            "What are Python generators?",
            workflow_type=WorkflowType.FULL_MULTI_AGENT,
            auto_revise=True,
            max_revisions=2,
        )
        self.assertEqual(full_pass.workflow_type, WorkflowType.FULL_MULTI_AGENT)
        self.assertTrue(full_pass.revision_triggered)
        self.assertEqual(full_pass.revisions_performed, 2)
        self.assertEqual(weak_writer.calls, 3)

    def test_progress_callback_and_events_track_execution(self) -> None:
        ticks: list[tuple[str, str, int]] = []
        orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
        )
        result = orchestrator.run_workflow(
            "What are Python generators?",
            workflow_type=WorkflowType.RESEARCH_AND_WRITING,
            progress_callback=lambda stage, status, pct: ticks.append((stage, status, pct)),
        )

        self.assertGreaterEqual(len(ticks), 3)
        self.assertEqual(ticks[-1][2], 100)
        assert result.progress is not None
        self.assertTrue(any("team_manager" in event for event in result.progress.events))
        self.assertTrue(any("research" in event for event in result.progress.events))
        self.assertTrue(any("writer" in event for event in result.progress.events))

    def test_error_recovery_handles_planner_writer_reviewer_and_revision_failures(self) -> None:
        # 1. Custom planner failure recovers via RuleBasedPlanner
        planner_recovered = MultiAgentOrchestrator(
            team_manager=TeamManagerAgent(planner=_FailingPlanner()),
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
        ).run_workflow("Find facts about Python generators", recover_on_error=True)
        self.assertEqual(planner_recovered.execution_status, "completed_with_recovery")
        self.assertEqual(planner_recovered.workflow_type, WorkflowType.RESEARCH_ONLY)
        self.assertTrue(planner_recovered.recovery_actions)

        # 2. Custom writer + custom reviewer failures recover via built-in Local providers
        agents_recovered = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
            writer_agent=WriterAgent(provider=_FailingWriterProvider()),
            reviewer_agent=ReviewerAgent(provider=_FailingReviewerProvider()),
        ).run_workflow("Explain Python generators", recover_on_error=True)
        self.assertEqual(agents_recovered.execution_status, "completed_with_recovery")
        self.assertEqual(len(agents_recovered.recovery_actions), 2)
        self.assertIsNotNone(agents_recovered.study_notes)
        self.assertIsNotNone(agents_recovered.review_report)
        self.assertIsNotNone(agents_recovered.final_output)

        # 3. Revision failure keeps initial draft when recover_on_error=True
        revision_recovered = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
            writer_agent=WriterAgent(provider=_RevisionFailureWriterProvider()),
        ).run_workflow(
            "Explain Python generators",
            auto_revise=True,
            max_revisions=1,
            recover_on_error=True,
        )
        self.assertEqual(revision_recovered.execution_status, "completed_with_recovery")
        self.assertIsNotNone(revision_recovered.study_notes)
        self.assertIsNotNone(revision_recovered.review_report)
        self.assertTrue(revision_recovered.recovery_actions)

        # 4. Missing API key NEVER generates fake research even with recover_on_error=True
        no_fake_research = MultiAgentOrchestrator(
            research_agent=ResearchAgent(settings=Settings(gemini_api_key=None)),
        ).run_workflow("Find facts about Python generators", recover_on_error=True)
        self.assertEqual(no_fake_research.execution_status, "failed")
        self.assertEqual(no_fake_research.error_code, "missing_api_key")
        self.assertIsNone(no_fake_research.research_report)
        self.assertIn("GEMINI_API_KEY", no_fake_research.recovery_hint or "")

    def test_api_handlers_expose_task_classification_and_dynamic_workflows(self) -> None:
        manager = TeamManagerAgent()
        test_user = AuthenticatedUser(user_id="user_auto_test")
        allow_rate = RateLimitDecision(
            allowed=True,
            limit=10,
            remaining=9,
            reset_timestamp=9999999999.0,
            retry_after_seconds=0,
            bypassed_in_dev=True,
        )
        plan_resp = create_agent_plan(
            PlanRequest(question="Find facts about Mars"),
            manager=manager,
            current_user=test_user,
        )
        self.assertEqual(plan_resp.task_type, TaskType.FACT_LOOKUP)
        self.assertEqual(plan_resp.workflow_type, WorkflowType.RESEARCH_ONLY)
        self.assertEqual(plan_resp.selected_agents, [AgentRole.RESEARCH])

        override_resp = create_agent_plan(
            PlanRequest(question="Explain Mars", workflow_type=WorkflowType.RESEARCH_AND_WRITING),
            manager=manager,
            current_user=test_user,
        )
        self.assertEqual(override_resp.workflow_type, WorkflowType.RESEARCH_AND_WRITING)
        self.assertEqual(override_resp.selected_agents, [AgentRole.RESEARCH, AgentRole.WRITER])

        writer_spy = _SpyWriterProvider()
        reviewer_spy = _SpyReviewerProvider()
        orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
            writer_agent=WriterAgent(provider=writer_spy),
            reviewer_agent=ReviewerAgent(provider=reviewer_spy),
        )
        wf_resp = run_multi_agent_workflow(
            WorkflowRequest(question="Find facts about Python generators"),
            current_user=test_user,
            _rate_limit=allow_rate,
            orchestrator=orchestrator,
        )
        self.assertEqual(wf_resp.workflow_type, WorkflowType.RESEARCH_ONLY)
        self.assertEqual(wf_resp.task_type, TaskType.FACT_LOOKUP)
        self.assertEqual(wf_resp.selected_agents, [AgentRole.RESEARCH])
        self.assertEqual(writer_spy.calls, 0)
        self.assertEqual(reviewer_spy.calls, 0)
        assert wf_resp.progress is not None
        self.assertEqual(wf_resp.progress.percent_complete, 100)


if __name__ == "__main__":
    unittest.main()
