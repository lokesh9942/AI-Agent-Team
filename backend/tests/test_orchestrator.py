"""Unit tests for MultiAgentOrchestrator using mocked providers."""

import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents import (  # noqa: E402
    MAX_REVISIONS_LIMIT,
    MissingAPIKeyError,
    MultiAgentOrchestrator,
    ResearchAgent,
    ResearchReport,
    ResearchSection,
    ReviewerAgent,
    ReviewGenerationError,
    ReviewReport,
    StageStatus,
    StudyNotes,
    StudySection,
    WriterAgent,
    WritingGenerationError,
    WritingStyle,
)
from app.core.config import Settings  # noqa: E402


def _sample_research_report(question: str = "How does photosynthesis convert sunlight into energy?") -> ResearchReport:
    return ResearchReport(
        question=question,
        title="How Photosynthesis Converts Sunlight into Chemical Energy",
        request_summary=(
            "Explains how plants capture sunlight in chloroplasts and produce glucose across two main stages."
        ),
        sections=[
            ResearchSection(
                heading="Light-Dependent Reactions",
                key_points=[
                    "Light-dependent reactions occur inside the thylakoid membranes of chloroplasts.",
                    "Chlorophyll absorbs sunlight energy to split water molecules and produce ATP and NADPH.",
                ],
            ),
            ResearchSection(
                heading="The Calvin Cycle",
                key_points=[
                    "The Calvin cycle occurs in the stroma using ATP and NADPH from stage one.",
                    "Enzymes convert carbon dioxide into glucose molecules for energy storage.",
                ],
            ),
        ],
        conclusion="Photosynthesis converts solar energy into stable chemical energy stored inside glucose.",
        mode="gemini",
        model="gemini-4-hydrogen",
    )


class _MockResearchProvider:
    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        return _sample_research_report(question=question)


class _SpyWriterProvider:
    """Records received inputs to verify structured ResearchReport handoff."""

    def __init__(self) -> None:
        self.received_types: list[type] = []
        self.received_styles: list[WritingStyle] = []
        self.received_instructions: list[str] = []

    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        self.received_types.append(type(report))
        self.received_styles.append(style)
        self.received_instructions.append(instructions)
        from app.agents.writer_agent import LocalWriterProvider

        return LocalWriterProvider().generate_study_notes(report, style=style, instructions=instructions)


class _SpyReviewerProvider:
    """Records received targets to verify structured StudyNotes handoff."""

    def __init__(self) -> None:
        self.received_types: list[type] = []

    def generate_review(self, target: ResearchReport | StudyNotes, focus: str = "") -> ReviewReport:
        self.received_types.append(type(target))
        from app.agents.reviewer_agent import LocalReviewerProvider

        return LocalReviewerProvider().generate_review(target, focus=focus)


class _FlawedThenGoodWriterProvider:
    """Returns weak notes on call 1 (missing conclusion & thin section) and fixed notes on call 2."""

    def __init__(self) -> None:
        self.calls = 0
        self.instructions_history: list[str] = []

    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        self.calls += 1
        self.instructions_history.append(instructions)
        if self.calls == 1:
            return StudyNotes(
                question=report.question,
                title="Note",
                style=style,
                overview="Short.",
                sections=[
                    StudySection(
                        heading="Misc",
                        summary="Weak draft.",
                        key_points=["Too short"],
                        detailed_explanation="",
                    )
                ],
                takeaways=[],
                conclusion="End.",
                markdown="# Note\n\nToo short.",
                mode="mock_flawed",
            )
        from app.agents.writer_agent import LocalWriterProvider

        return LocalWriterProvider().generate_study_notes(report, style=style, instructions=instructions)


class _AlwaysFlawedWriterProvider:
    """Always produces weak notes so we can verify max_revisions prevents infinite loops."""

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
                    summary="Weak draft.",
                    key_points=["Too short"],
                    detailed_explanation="",
                )
            ],
            takeaways=[],
            conclusion="End.",
            markdown="# Note\n\nToo short.",
            mode="mock_always_flawed",
        )


class _FailingWriterProvider:
    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        raise WritingGenerationError("Simulated writer failure")


class _FailingReviewerProvider:
    def generate_review(self, target: ResearchReport | StudyNotes, focus: str = "") -> ReviewReport:
        raise ReviewGenerationError("Simulated reviewer failure")


class _FailingRevisionWriterProvider:
    """Succeeds on initial draft (weak), then fails on revision call."""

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
            return StudyNotes(
                question=report.question,
                title="Note",
                style=style,
                overview="Short.",
                sections=[
                    StudySection(
                        heading="Misc",
                        summary="Weak draft.",
                        key_points=["Too short"],
                        detailed_explanation="",
                    )
                ],
                takeaways=[],
                conclusion="End.",
                markdown="# Note\n\nToo short.",
            )
        raise RuntimeError("Simulated revision outage")


class TestMultiAgentOrchestrator(unittest.TestCase):
    """Tests covering structured handoffs, stage statuses, error isolation, and revision loops."""

    def test_executes_full_pipeline_passing_structured_objects(self) -> None:
        writer_spy = _SpyWriterProvider()
        reviewer_spy = _SpyReviewerProvider()
        orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
            writer_agent=WriterAgent(provider=writer_spy),
            reviewer_agent=ReviewerAgent(provider=reviewer_spy),
        )

        result = orchestrator.run_workflow("How does photosynthesis convert sunlight into energy?")

        self.assertEqual(result.execution_status, "completed")
        self.assertIsNone(result.error)
        self.assertEqual(writer_spy.received_types, [ResearchReport])
        self.assertEqual(reviewer_spy.received_types, [StudyNotes])
        self.assertEqual(writer_spy.received_styles, [WritingStyle.DETAILED])

        self.assertEqual([s.stage for s in result.stages], ["team_manager", "research", "writer", "reviewer"])
        self.assertTrue(all(s.status is StageStatus.COMPLETED for s in result.stages))

        self.assertIsNotNone(result.team_plan)
        self.assertIsNotNone(result.research_report)
        self.assertIsNotNone(result.study_notes)
        self.assertIsNotNone(result.review_report)
        self.assertIsNotNone(result.final_output)
        assert result.final_output is not None
        self.assertGreaterEqual(result.final_output.quality_score or 0, 90)
        self.assertFalse(result.final_output.factual_accuracy_verified)
        self.assertIn("not been verified", result.final_output.verification_disclaimer.lower())
        self.assertTrue(result.final_output.ready_for_study)
        self.assertFalse(result.revision_triggered)
        self.assertEqual(result.revisions_performed, 0)

    def test_infers_summary_style_or_honors_explicit_style(self) -> None:
        writer_spy = _SpyWriterProvider()
        orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
            writer_agent=WriterAgent(provider=writer_spy),
        )

        orchestrator.run_workflow("Summarize how photosynthesis converts sunlight into energy")
        self.assertEqual(writer_spy.received_styles[-1], WritingStyle.SUMMARY)

        orchestrator.run_workflow(
            "Summarize photosynthesis",
            writing_style=WritingStyle.DETAILED,
        )
        self.assertEqual(writer_spy.received_styles[-1], WritingStyle.DETAILED)

    def test_revises_notes_when_reviewer_finds_important_issues(self) -> None:
        flawed_then_good = _FlawedThenGoodWriterProvider()
        orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
            writer_agent=WriterAgent(provider=flawed_then_good),
        )

        result = orchestrator.run_workflow(
            "How does photosynthesis convert sunlight into energy?",
            auto_revise=True,
            max_revisions=2,
        )

        self.assertEqual(result.execution_status, "completed")
        self.assertTrue(result.revision_triggered)
        self.assertEqual(result.revisions_performed, 1)
        self.assertEqual(flawed_then_good.calls, 2)
        self.assertIn("Revision 1", flawed_then_good.instructions_history[1])

        assert result.review_report is not None
        assert result.final_output is not None
        self.assertGreaterEqual(result.review_report.quality_score, 90)
        self.assertTrue(result.final_output.ready_for_study)

        stage_map = {s.stage: s for s in result.stages}
        self.assertEqual(stage_map["writer"].attempts, 2)
        self.assertEqual(stage_map["reviewer"].attempts, 2)

    def test_stops_revision_loop_at_max_revisions_and_respects_auto_revise_false(self) -> None:
        always_flawed = _AlwaysFlawedWriterProvider()
        orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
            writer_agent=WriterAgent(provider=always_flawed),
        )

        bounded = orchestrator.run_workflow(
            "How does photosynthesis convert sunlight into energy?",
            auto_revise=True,
            max_revisions=2,
        )
        self.assertEqual(bounded.execution_status, "completed")
        self.assertTrue(bounded.revision_triggered)
        self.assertEqual(bounded.revisions_performed, 2)
        self.assertEqual(always_flawed.calls, 3)  # 1 initial + 2 revisions
        assert bounded.final_output is not None
        self.assertFalse(bounded.final_output.ready_for_study)

        always_flawed.calls = 0
        no_revise = orchestrator.run_workflow(
            "How does photosynthesis convert sunlight into energy?",
            auto_revise=False,
            max_revisions=2,
        )
        self.assertFalse(no_revise.revision_triggered)
        self.assertEqual(no_revise.revisions_performed, 0)
        self.assertEqual(always_flawed.calls, 1)

    def test_handles_team_manager_and_research_errors_without_crashing(self) -> None:
        orchestrator_no_key = MultiAgentOrchestrator(
            research_agent=ResearchAgent(settings=Settings(gemini_api_key=None))
        )

        bad_question = orchestrator_no_key.run_workflow("   ")
        self.assertEqual(bad_question.execution_status, "failed")
        self.assertEqual(bad_question.error_stage, "team_manager")
        self.assertEqual(bad_question.error_code, "invalid_question")
        self.assertEqual(bad_question.stages[0].status, StageStatus.FAILED)
        self.assertEqual(bad_question.stages[1].status, StageStatus.SKIPPED)

        missing_key = orchestrator_no_key.run_workflow("Explain photosynthesis")
        self.assertEqual(missing_key.execution_status, "failed")
        self.assertEqual(missing_key.error_stage, "research")
        self.assertEqual(missing_key.error_code, "missing_api_key")
        self.assertIsNotNone(missing_key.team_plan)
        self.assertIsNone(missing_key.research_report)
        self.assertIsNone(missing_key.final_output)
        self.assertEqual(missing_key.stages[0].status, StageStatus.COMPLETED)
        self.assertEqual(missing_key.stages[1].status, StageStatus.FAILED)
        self.assertEqual(missing_key.stages[2].status, StageStatus.SKIPPED)
        self.assertEqual(missing_key.stages[3].status, StageStatus.SKIPPED)

    def test_handles_writer_reviewer_and_revision_errors_gracefully(self) -> None:
        writer_fail = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
            writer_agent=WriterAgent(provider=_FailingWriterProvider()),
        ).run_workflow("Explain photosynthesis")
        self.assertEqual(writer_fail.execution_status, "partial_failure")
        self.assertEqual(writer_fail.error_stage, "writer")
        self.assertIsNotNone(writer_fail.research_report)
        self.assertIsNone(writer_fail.study_notes)
        self.assertEqual(writer_fail.stages[2].status, StageStatus.FAILED)
        self.assertEqual(writer_fail.stages[3].status, StageStatus.SKIPPED)

        reviewer_fail = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
            reviewer_agent=ReviewerAgent(provider=_FailingReviewerProvider()),
        ).run_workflow("Explain photosynthesis")
        self.assertEqual(reviewer_fail.execution_status, "partial_failure")
        self.assertEqual(reviewer_fail.error_stage, "reviewer")
        self.assertIsNotNone(reviewer_fail.study_notes)
        self.assertIsNotNone(reviewer_fail.final_output)
        assert reviewer_fail.final_output is not None
        self.assertFalse(reviewer_fail.final_output.ready_for_study)
        self.assertEqual(reviewer_fail.stages[3].status, StageStatus.FAILED)

        revision_fail = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
            writer_agent=WriterAgent(provider=_FailingRevisionWriterProvider()),
        ).run_workflow("Explain photosynthesis", auto_revise=True, max_revisions=1)
        self.assertEqual(revision_fail.execution_status, "partial_failure")
        self.assertEqual(revision_fail.error_stage, "writer_revision")
        self.assertIsNotNone(revision_fail.study_notes)
        self.assertIsNotNone(revision_fail.review_report)

    def test_rejects_out_of_bounds_options_cleanly(self) -> None:
        orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
        )
        too_many = orchestrator.run_workflow("Explain HTTP", max_revisions=MAX_REVISIONS_LIMIT + 1)
        self.assertEqual(too_many.execution_status, "failed")
        self.assertEqual(too_many.error_code, "invalid_configuration")

        bad_style = orchestrator.run_workflow("Explain HTTP", writing_style="poem")
        self.assertEqual(bad_style.execution_status, "failed")
        self.assertEqual(bad_style.error_code, "invalid_configuration")


if __name__ == "__main__":
    unittest.main()
