"""Unit tests for the Team Manager Agent."""

import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents import (  # noqa: E402
    AgentPlanningError,
    AgentRole,
    InvalidQuestionError,
    TeamManagerAgent,
    TeamPlan,
    WorkflowStep,
)
from app.agents.team_manager import MAX_QUESTION_LENGTH  # noqa: E402


class MockGeminiPlanner:
    """Simple test double simulating a future Gemini-backed planner."""

    def plan(self, question: str) -> TeamPlan:
        return TeamPlan(
            question=question,
            primary_agent=AgentRole.RESEARCH,
            intent="gemini_study_plan",
            workflow=[
                WorkflowStep(step_number=1, agent=AgentRole.RESEARCH, task=f"Research: {question}"),
                WorkflowStep(step_number=2, agent=AgentRole.WRITER, task="Write notes", depends_on=[1]),
                WorkflowStep(step_number=3, agent=AgentRole.REVIEWER, task="Review notes", depends_on=[2]),
            ],
            reasoning="Planned by mock Gemini planner.",
            mode="gemini_mock",
        )


class FailingPlanner:
    """Test double that raises an unexpected error."""

    def plan(self, question: str) -> TeamPlan:
        raise RuntimeError("Simulated provider outage")


class EmptyWorkflowPlanner:
    """Test double that returns an invalid empty workflow."""

    def plan(self, question: str) -> TeamPlan:
        return TeamPlan(
            question=question,
            primary_agent=AgentRole.RESEARCH,
            intent="broken",
            workflow=[],
            reasoning="Missing workflow steps.",
        )


class TestTeamManagerAgent(unittest.TestCase):
    """Tests covering routing, workflows, validation, and planner extensibility."""

    def setUp(self) -> None:
        self.manager = TeamManagerAgent()

    def test_routes_research_question(self) -> None:
        plan = self.manager.create_plan("What is machine learning and how does it work?")
        self.assertEqual(plan.primary_agent, AgentRole.RESEARCH)
        self.assertEqual(plan.intent, "research_and_study")
        self.assertEqual(plan.mode, "rule_based")

    def test_routes_writer_question(self) -> None:
        plan = self.manager.create_plan("Write a study guide on Python functions")
        self.assertEqual(plan.primary_agent, AgentRole.WRITER)
        self.assertEqual(plan.intent, "content_writing")

    def test_routes_reviewer_question(self) -> None:
        plan = self.manager.create_plan("Review and proofread my essay draft on climate change")
        self.assertEqual(plan.primary_agent, AgentRole.REVIEWER)
        self.assertEqual(plan.intent, "review_and_feedback")

    def test_defaults_to_research_when_no_keywords_match(self) -> None:
        specialist = self.manager.identify_specialist("Photosynthesis")
        self.assertEqual(specialist, AgentRole.RESEARCH)

    def test_workflow_prepares_all_three_agents_in_valid_order(self) -> None:
        questions = [
            "Explain neural networks",
            "Summarize World War II for my exam",
            "Check my chemistry notes for mistakes",
        ]
        for question in questions:
            with self.subTest(question=question):
                plan = self.manager.create_plan(question)
                self.assertEqual(len(plan.workflow), 3)
                roles_in_plan = {step.agent for step in plan.workflow}
                self.assertEqual(
                    roles_in_plan,
                    {AgentRole.RESEARCH, AgentRole.WRITER, AgentRole.REVIEWER},
                )
                self.assertEqual([step.step_number for step in plan.workflow], [1, 2, 3])
                for step in plan.workflow:
                    self.assertTrue(step.task.strip())
                    for dep in step.depends_on:
                        self.assertLess(dep, step.step_number)

    def test_normalizes_extra_whitespace(self) -> None:
        plan = self.manager.create_plan("   Explain   HTTP   methods   ")
        self.assertEqual(plan.question, "Explain HTTP methods")

    def test_rejects_invalid_questions(self) -> None:
        bad_inputs: list[object] = [
            "",
            "   ",
            "hi",
            "???",
            "a" * (MAX_QUESTION_LENGTH + 1),
            123,
            None,
        ]
        for bad_input in bad_inputs:
            with self.subTest(bad_input=bad_input):
                with self.assertRaises(InvalidQuestionError):
                    self.manager.create_plan(bad_input)  # type: ignore[arg-type]

    def test_supports_swapping_planner_for_future_gemini_integration(self) -> None:
        manager = TeamManagerAgent(planner=MockGeminiPlanner())
        plan = manager.create_plan("Explain retrieval-augmented generation")
        self.assertEqual(plan.mode, "gemini_mock")
        self.assertEqual(plan.intent, "gemini_study_plan")

    def test_rejects_invalid_planner_object(self) -> None:
        with self.assertRaises(TypeError):
            TeamManagerAgent(planner="not-a-planner")  # type: ignore[arg-type]

    def test_wraps_unexpected_planner_failure(self) -> None:
        manager = TeamManagerAgent(planner=FailingPlanner())
        with self.assertRaises(AgentPlanningError):
            manager.create_plan("Explain Python decorators")

    def test_rejects_empty_workflow_from_planner(self) -> None:
        manager = TeamManagerAgent(planner=EmptyWorkflowPlanner())
        with self.assertRaises(AgentPlanningError):
            manager.create_plan("Explain Python decorators")


if __name__ == "__main__":
    unittest.main()
