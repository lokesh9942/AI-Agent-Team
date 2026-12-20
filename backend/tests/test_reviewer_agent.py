"""Unit tests for the Reviewer Agent using sample and mocked data."""

import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents import (  # noqa: E402
    AgentRole,
    BaseReviewerProvider,
    BaseSpecialistAgent,
    InvalidQuestionError,
    InvalidReviewInputError,
    ResearchAgent,
    ResearchReport,
    ResearchSection,
    ReviewCategory,
    ReviewerAgent,
    ReviewGenerationError,
    ReviewIssue,
    ReviewReport,
    ReviewSuggestion,
    StudyNotes,
    StudySection,
    TeamManagerAgent,
    WriterAgent,
    WritingStyle,
)


def _high_quality_research_report() -> ResearchReport:
    """Create a well-structured sample ResearchReport."""
    return ResearchReport(
        question="How does photosynthesis convert sunlight into chemical energy?",
        title="How Photosynthesis Converts Sunlight into Chemical Energy",
        request_summary=(
            "Explains how plants capture sunlight in chloroplasts and convert carbon dioxide "
            "and water into glucose across two main stages."
        ),
        sections=[
            ResearchSection(
                heading="Light-Dependent Reactions",
                key_points=[
                    "Light-dependent reactions occur inside the thylakoid membranes of chloroplasts.",
                    "Chlorophyll absorbs sunlight energy to split water molecules and release oxygen.",
                    "This stage produces ATP and NADPH to carry energy to the next stage.",
                ],
            ),
            ResearchSection(
                heading="The Calvin Cycle",
                key_points=[
                    "The Calvin cycle takes place in the chloroplast stroma without needing direct light.",
                    "Enzymes use ATP and NADPH to convert carbon dioxide into glucose molecules.",
                ],
            ),
        ],
        conclusion=(
            "Together, light-dependent reactions and the Calvin cycle transform solar energy "
            "into stable chemical energy stored in glucose."
        ),
        mode="gemini",
        model="gemini-4-hydrogen",
    )


def _flawed_research_report() -> ResearchReport:
    """Create a deliberately weak ResearchReport triggering all 5 review categories."""
    shared_text = "Computers use binary numbers and stuff etc."
    return ResearchReport(
        question="How does photosynthesis convert sunlight into chemical energy?",
        title="Note",
        request_summary=shared_text,
        sections=[
            ResearchSection(
                heading="Misc",
                key_points=[
                    "Too short",
                    "Computers use binary numbers and stuff etc.",
                    "Computers use binary numbers and stuff etc.",
                ],
            )
        ],
        conclusion=shared_text,
        mode="gemini",
        model="gemini-4-hydrogen",
    )


class _MockResearchProvider:
    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        return _high_quality_research_report()


class _MockGeminiReviewerProvider:
    """Mocked external reviewer provider proving BaseReviewerProvider pluggability."""

    def generate_review(
        self,
        target: ResearchReport | StudyNotes,
        focus: str = "",
    ) -> ReviewReport:
        return ReviewReport(
            target_type="StudyNotes" if isinstance(target, StudyNotes) else "ResearchReport",
            title=target.title,
            question=target.question,
            quality_score=88,
            category_scores={
                ReviewCategory.CLARITY: 18,
                ReviewCategory.COMPLETENESS: 17,
                ReviewCategory.RELEVANCE: 19,
                ReviewCategory.REPETITION: 18,
                ReviewCategory.ORGANIZATION: 16,
            },
            strengths=["Clear explanation of photosynthetic stages."],
            weaknesses=["Could include an everyday analogy."],
            issues=[
                ReviewIssue(
                    category=ReviewCategory.ORGANIZATION,
                    severity="low",
                    message="Adding a short summary table would improve scanning.",
                    location="Overview",
                )
            ],
            suggestions=[
                ReviewSuggestion(
                    category=ReviewCategory.ORGANIZATION,
                    action="Add a comparison bullet between Light Reactions and Calvin Cycle.",
                    priority="low",
                )
            ],
            factual_accuracy_verified=False,
            mode="gemini_mock",
        )


class _FailingReviewerProvider:
    def generate_review(self, target: ResearchReport | StudyNotes, focus: str = "") -> ReviewReport:
        raise RuntimeError("Simulated provider error")


class _BadScoreReviewerProvider:
    def generate_review(self, target: ResearchReport | StudyNotes, focus: str = "") -> ReviewReport:
        return ReviewReport(
            target_type="ResearchReport",
            title=target.title,
            question=target.question,
            quality_score=150,
            category_scores={category: 20 for category in ReviewCategory},
            strengths=[],
            weaknesses=[],
            issues=[],
            suggestions=[],
        )


class _MissingDisclaimerProvider:
    def generate_review(self, target: ResearchReport | StudyNotes, focus: str = "") -> ReviewReport:
        return ReviewReport(
            target_type="ResearchReport",
            title=target.title,
            question=target.question,
            quality_score=80,
            category_scores={category: 16 for category in ReviewCategory},
            strengths=["Readable"],
            weaknesses=[],
            issues=[],
            suggestions=[],
            verification_disclaimer="   ",
        )


class TestReviewerAgent(unittest.TestCase):
    """Tests for ReviewerAgent scoring, categories, integration, and error handling."""

    def setUp(self) -> None:
        self.reviewer = ReviewerAgent()
        self.writer = WriterAgent()

    def test_implements_base_specialist_agent_protocol(self) -> None:
        self.assertIsInstance(self.reviewer, BaseSpecialistAgent)
        self.assertEqual(self.reviewer.role, AgentRole.REVIEWER)
        self.assertTrue(self.reviewer.description.strip())

    def test_reviews_high_quality_research_report(self) -> None:
        report = _high_quality_research_report()
        review = self.reviewer.review(report)

        self.assertEqual(review.target_type, "ResearchReport")
        self.assertEqual(review.mode, "local_deterministic")
        self.assertGreaterEqual(review.quality_score, 90)
        self.assertLessEqual(review.quality_score, 100)
        self.assertEqual(set(review.category_scores.keys()), set(ReviewCategory))
        self.assertTrue(review.strengths)
        self.assertFalse(review.factual_accuracy_verified)
        self.assertIn("not been verified", review.verification_disclaimer.lower())

        markdown = review.to_markdown()
        self.assertIn("# Review Report:", markdown)
        self.assertIn("## Category Scores", markdown)
        self.assertIn("not been verified", markdown.lower())
        self.assertNotIn("facts verified", markdown.lower())

    def test_reviews_study_notes_summary_and_detailed(self) -> None:
        report = _high_quality_research_report()

        summary_notes = self.writer.write_notes(report, style=WritingStyle.SUMMARY)
        summary_review = self.reviewer.review(summary_notes)
        self.assertEqual(summary_review.target_type, "StudyNotes")
        self.assertGreaterEqual(summary_review.quality_score, 85)

        detailed_notes = self.writer.write_notes(report, style=WritingStyle.DETAILED)
        detailed_review = self.reviewer.review(detailed_notes)
        self.assertEqual(detailed_review.target_type, "StudyNotes")
        self.assertGreaterEqual(detailed_review.quality_score, 90)

    def test_detects_weaknesses_across_all_five_categories(self) -> None:
        flawed = _flawed_research_report()
        review = self.reviewer.review(flawed)

        self.assertLess(review.quality_score, 60)
        self.assertTrue(review.weaknesses)
        self.assertTrue(review.suggestions)

        issue_categories = {issue.category for issue in review.issues}
        self.assertEqual(
            issue_categories,
            {
                ReviewCategory.CLARITY,
                ReviewCategory.COMPLETENESS,
                ReviewCategory.RELEVANCE,
                ReviewCategory.REPETITION,
                ReviewCategory.ORGANIZATION,
            },
        )
        self.assertFalse(review.factual_accuracy_verified)

    def test_flags_incomplete_detailed_study_notes(self) -> None:
        incomplete_notes = StudyNotes(
            question="Explain Python decorators",
            title="Python Decorators",
            style=WritingStyle.DETAILED,
            overview="Explains Python decorators clearly.",
            sections=[
                StudySection(
                    heading="Wrapper Functions",
                    summary="Short intro.",
                    key_points=["Decorators wrap functions to extend behavior cleanly."],
                    detailed_explanation="",
                )
            ],
            takeaways=[],
            conclusion="Decorators keep reusable logic clean.",
            markdown="# Python Decorators",
        )
        review = self.reviewer.review(incomplete_notes)
        self.assertLess(review.category_scores[ReviewCategory.COMPLETENESS], 20)
        self.assertTrue(
            any(s.category is ReviewCategory.COMPLETENESS for s in review.suggestions)
        )

    def test_integrates_with_team_manager_researcher_and_writer_pipeline(self) -> None:
        manager = TeamManagerAgent()
        researcher = ResearchAgent(provider=_MockResearchProvider())

        plan = manager.create_plan("Explain how photosynthesis converts sunlight into energy")
        self.assertEqual([step.agent for step in plan.workflow], [
            AgentRole.RESEARCH,
            AgentRole.WRITER,
            AgentRole.REVIEWER,
        ])

        research_md = researcher.run(plan.workflow[0].task)
        notes_md = self.writer.run(plan.workflow[1].task, context=research_md)
        review_md = self.reviewer.run(plan.workflow[2].task, context=notes_md)

        self.assertIn("# Review Report: How Photosynthesis Converts Sunlight into Chemical Energy", review_md)
        self.assertIn("**Reviewed Target:** StudyNotes", review_md)
        self.assertIn("## Strengths", review_md)
        self.assertIn("not been verified", review_md.lower())

        # Also verify reviewing ResearchAgent Markdown output directly via .run()
        direct_research_review = self.reviewer.run(
            "Review this research report for clarity and completeness",
            context=research_md,
        )
        self.assertIn("**Reviewed Target:** ResearchReport", direct_research_review)

    def test_supports_custom_reviewer_provider(self) -> None:
        custom_provider = _MockGeminiReviewerProvider()
        self.assertIsInstance(custom_provider, BaseReviewerProvider)

        custom_reviewer = ReviewerAgent(provider=custom_provider)
        review = custom_reviewer.review(_high_quality_research_report())
        self.assertEqual(review.mode, "gemini_mock")
        self.assertEqual(review.quality_score, 88)
        self.assertFalse(review.factual_accuracy_verified)

    def test_validates_inputs_and_wraps_provider_errors(self) -> None:
        with self.assertRaises(InvalidReviewInputError):
            self.reviewer.review("raw text is not a model")  # type: ignore[arg-type]

        empty_sections = ResearchReport(
            question="What is SQL?",
            title="SQL Basics",
            request_summary="Summary",
            sections=[],
            conclusion="Conclusion",
        )
        with self.assertRaises(InvalidReviewInputError):
            self.reviewer.review(empty_sections)

        with self.assertRaises(InvalidReviewInputError):
            self.reviewer.review(_high_quality_research_report(), focus="x" * 1001)

        with self.assertRaises(InvalidQuestionError):
            self.reviewer.run("   ", context="Valid content")

        with self.assertRaises(InvalidReviewInputError):
            self.reviewer.run("Review these notes", context="   ")

        with self.assertRaises(TypeError):
            ReviewerAgent(provider="not-a-provider")  # type: ignore[arg-type]

        with self.assertRaises(ReviewGenerationError):
            ReviewerAgent(provider=_FailingReviewerProvider()).review(_high_quality_research_report())

        with self.assertRaises(ReviewGenerationError):
            ReviewerAgent(provider=_BadScoreReviewerProvider()).review(_high_quality_research_report())

        with self.assertRaises(ReviewGenerationError):
            ReviewerAgent(provider=_MissingDisclaimerProvider()).review(_high_quality_research_report())


if __name__ == "__main__":
    unittest.main()
