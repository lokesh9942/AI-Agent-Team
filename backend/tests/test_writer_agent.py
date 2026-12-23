"""Unit tests for the Writer Agent using mocked ResearchReport data and mocked providers."""

import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents import (  # noqa: E402
    AgentRole,
    BaseSpecialistAgent,
    InvalidQuestionError,
    InvalidReportError,
    InvalidWritingStyleError,
    ResearchAgent,
    ResearchReport,
    ResearchSection,
    ResearchSource,
    StudyNotes,
    StudySection,
    TeamManagerAgent,
    WriterAgent,
    WritingGenerationError,
    WritingStyle,
)


def _sample_research_report() -> ResearchReport:
    """Create a realistic mocked ResearchReport as if returned by ResearchAgent."""
    return ResearchReport(
        question="How does photosynthesis convert sunlight into chemical energy?",
        title="How Photosynthesis Works",
        request_summary="Explains the two main biological stages plants use to capture sunlight and make glucose.",
        sections=[
            ResearchSection(
                heading="Light-Dependent Reactions",
                key_points=[
                    "Occur in the thylakoid membranes inside chloroplasts.",
                    "Chlorophyll absorbs sunlight and splits water molecules, releasing oxygen.",
                    "Energy is temporarily stored in ATP and NADPH molecules.",
                    "Water acts as the primary electron donor in this stage.",
                ],
            ),
            ResearchSection(
                heading="The Calvin Cycle",
                key_points=[
                    "Takes place in the chloroplast stroma without requiring direct sunlight.",
                    "Uses ATP and NADPH from stage one to convert CO2 into glucose.",
                ],
            ),
        ],
        conclusion="Photosynthesis captures solar energy and stores it safely in glucose molecules.",
        mode="gemini",
        model="gemini-4-hydrogen",
    )


class _MockResearchProvider:
    """Mock research provider returning a deterministic ResearchReport."""

    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        return _sample_research_report()


class _MockCustomWriterProvider:
    """Mock writer provider demonstrating pluggability (e.g., future Gemini Writer)."""

    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        return StudyNotes(
            question=report.question,
            title=report.title,
            style=style,
            overview=f"Custom overview for {report.title}",
            sections=[
                StudySection(
                    heading=report.sections[0].heading,
                    summary="Custom mocked section summary.",
                    key_points=report.sections[0].key_points[:1],
                    detailed_explanation="Custom explanation.",
                )
            ],
            takeaways=["Mocked takeaway"],
            conclusion=report.conclusion,
            markdown=f"# {report.title}\n\nCustom mocked Markdown ({style.value}).",
            mode="gemini_mock",
        )


class _FailingWriterProvider:
    """Mock provider simulating an unexpected runtime failure."""

    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        raise RuntimeError("Simulated writer failure")


class _BrokenStudyNotesProvider:
    """Mock provider returning an incomplete StudyNotes object."""

    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        return StudyNotes(
            question=report.question,
            title="",
            style=style,
            overview="",
            sections=[],
            takeaways=[],
            conclusion="",
            markdown="",
        )


class TestWriterAgent(unittest.TestCase):
    """Tests covering summaries, detailed study guides, Markdown output, and BaseSpecialistAgent compliance."""

    def setUp(self) -> None:
        self.writer = WriterAgent()
        self.report = _sample_research_report()

    def test_implements_base_specialist_agent_protocol(self) -> None:
        self.assertIsInstance(self.writer, BaseSpecialistAgent)
        self.assertEqual(self.writer.role, AgentRole.WRITER)
        self.assertTrue(self.writer.description.strip())

    def test_generates_summary_notes_in_markdown(self) -> None:
        notes = self.writer.write_notes(self.report, style="summary")
        self.assertEqual(notes.style, WritingStyle.SUMMARY)
        self.assertEqual(notes.mode, "local_structured")
        self.assertEqual(len(notes.sections), 2)
        # Summary style condenses section bullets to at most 3 points and omits long explanations.
        self.assertEqual(len(notes.sections[0].key_points), 3)
        self.assertEqual(notes.sections[0].detailed_explanation, "")

        md = notes.to_markdown()
        self.assertIn("# How Photosynthesis Works (Summary Notes)", md)
        self.assertIn("## Quick Overview", md)
        self.assertIn("### Light-Dependent Reactions", md)
        self.assertIn("## Key Takeaways", md)
        self.assertIn("## Conclusion", md)

    def test_generates_detailed_study_notes_in_markdown(self) -> None:
        notes = self.writer.write_notes(
            self.report,
            style=WritingStyle.DETAILED,
            instructions="Emphasize stages and molecules",
        )
        self.assertEqual(notes.style, WritingStyle.DETAILED)
        self.assertEqual(len(notes.sections[0].key_points), 4)
        self.assertTrue(notes.sections[0].detailed_explanation)
        self.assertIn("ATP and NADPH", notes.sections[0].detailed_explanation)

        md = self.writer.write_markdown(
            self.report,
            style=WritingStyle.DETAILED,
            instructions="Emphasize stages and molecules",
        )
        self.assertIn("# How Photosynthesis Works (Detailed Study Guide)", md)
        self.assertIn("> **Writing Focus:** Emphasize stages and molecules", md)
        self.assertIn("## 1. Light-Dependent Reactions", md)
        self.assertIn("### Key Points", md)
        self.assertIn("## Review Takeaways", md)
        self.assertIn("## Conclusion", md)

    def test_works_end_to_end_with_team_manager_and_mocked_research_agent(self) -> None:
        manager = TeamManagerAgent()
        researcher = ResearchAgent(provider=_MockResearchProvider())

        plan = manager.create_plan("Write a summary study guide on photosynthesis")
        research_step = plan.workflow[0]
        writer_step = plan.workflow[1]
        self.assertEqual(research_step.agent, AgentRole.RESEARCH)
        self.assertEqual(writer_step.agent, AgentRole.WRITER)

        research_markdown = researcher.run(research_step.task)
        writer_markdown = self.writer.run(writer_step.task, context=research_markdown)

        self.assertIn("# How Photosynthesis Works", writer_markdown)
        self.assertIn("Light-Dependent Reactions", writer_markdown)
        self.assertIn("The Calvin Cycle", writer_markdown)
        self.assertIn("## Conclusion", writer_markdown)

    def test_run_infers_summary_vs_detailed_from_task_and_handles_plain_context(self) -> None:
        summary_md = self.writer.run(
            "Summarize these notes",
            context="HTTP GET reads data.\nHTTP POST creates resources.",
        )
        self.assertIn("(Summary Notes)", summary_md)
        self.assertIn("HTTP GET reads data.", summary_md)

        detailed_md = self.writer.run(
            "Explain HTTP methods for beginners",
            context="HTTP GET reads data.\nHTTP POST creates resources.",
        )
        self.assertIn("(Detailed Study Guide)", detailed_md)

    def test_rejects_invalid_report_and_style_inputs(self) -> None:
        with self.assertRaises(InvalidReportError):
            self.writer.write_notes("not-a-report")  # type: ignore[arg-type]

        empty_sections_report = ResearchReport(
            question="What is SQL?",
            title="SQL Basics",
            request_summary="Overview of SQL.",
            sections=[],
            conclusion="SQL queries relational databases.",
        )
        with self.assertRaises(InvalidReportError):
            self.writer.write_notes(empty_sections_report)

        blank_points_report = ResearchReport(
            question="What is SQL?",
            title="SQL Basics",
            request_summary="Overview of SQL.",
            sections=[ResearchSection(heading="Queries", key_points=["   "])],
            conclusion="SQL queries relational databases.",
        )
        with self.assertRaises(InvalidReportError):
            self.writer.write_notes(blank_points_report)

        with self.assertRaises(InvalidWritingStyleError):
            self.writer.write_notes(self.report, style="poem")

    def test_run_validates_task_and_context(self) -> None:
        with self.assertRaises(InvalidQuestionError):
            self.writer.run("  ", context="Some research text")

        with self.assertRaises(InvalidReportError):
            self.writer.run("Write study notes", context="   ")

    def test_supports_custom_mock_writer_provider_and_wraps_errors(self) -> None:
        custom_writer = WriterAgent(provider=_MockCustomWriterProvider())
        notes = custom_writer.write_notes(self.report, style="summary")
        self.assertEqual(notes.mode, "gemini_mock")
        self.assertIn("Custom mocked Markdown (summary)", notes.to_markdown())

        with self.assertRaises(TypeError):
            WriterAgent(provider="not-a-provider")  # type: ignore[arg-type]

        failing_writer = WriterAgent(provider=_FailingWriterProvider())
        with self.assertRaises(WritingGenerationError):
            failing_writer.write_notes(self.report)

        broken_writer = WriterAgent(provider=_BrokenStudyNotesProvider())
        with self.assertRaises(WritingGenerationError):
            broken_writer.write_notes(self.report)

    def test_validate_report_preserves_web_search_and_source_metadata(self) -> None:
        captured_reports: list[ResearchReport] = []

        class _CapturingWriterProvider:
            def generate_study_notes(
                self,
                report: ResearchReport,
                style: WritingStyle = WritingStyle.DETAILED,
                instructions: str = "",
            ) -> StudyNotes:
                captured_reports.append(report)
                return _MockCustomWriterProvider().generate_study_notes(
                    report,
                    style=style,
                    instructions=instructions,
                )

        source = ResearchSource(
            title="OpenStax Biology",
            url="https://openstax.org/books/biology-2e/pages/8-1-overview-of-photosynthesis",
            description="Photosynthesis stages overview.",
            provider="tavily",
        )
        sourced_report = ResearchReport(
            question="  How does   photosynthesis work?  ",
            title="  How Photosynthesis Works  ",
            request_summary="  Explains light reactions and the Calvin cycle. ",
            sections=self.report.sections,
            conclusion="  Stores sunlight energy as glucose. ",
            mode="gemini",
            model="gemini-4-hydrogen",
            sources=[source],
            knowledge_basis="web_search_and_gemini",
            web_search_used=True,
            sources_opened_verified=False,
            source_verification_note="Snippets retrieved; pages not opened.",
        )

        validated = self.writer.validate_report(sourced_report)
        self.assertEqual(validated.sources, [source])
        self.assertEqual(validated.knowledge_basis, "web_search_and_gemini")
        self.assertTrue(validated.web_search_used)
        self.assertFalse(validated.sources_opened_verified)
        self.assertEqual(validated.source_verification_note, "Snippets retrieved; pages not opened.")

        capturing_writer = WriterAgent(provider=_CapturingWriterProvider())
        capturing_writer.write_notes(sourced_report)
        self.assertEqual(len(captured_reports), 1)
        self.assertEqual(captured_reports[0].sources, [source])
        self.assertEqual(captured_reports[0].knowledge_basis, "web_search_and_gemini")
        self.assertTrue(captured_reports[0].web_search_used)


if __name__ == "__main__":
    unittest.main()
