"""Writer Agent that turns ResearchReport data into Markdown study notes."""

import re

from app.agents.base import BaseWriterProvider
from app.agents.models import (
    AgentRole,
    InvalidQuestionError,
    InvalidReportError,
    InvalidWritingStyleError,
    ResearchReport,
    ResearchSection,
    StudyNotes,
    StudySection,
    WritingGenerationError,
    WritingStyle,
    validate_question_text,
)

MAX_INSTRUCTIONS_LENGTH = 1000
MAX_SUMMARY_POINTS_PER_SECTION = 3

_SUMMARY_TASK_PATTERN = re.compile(
    r"\b(?:summary|summarize|brief|concise|recap|cheat sheet|highlights?|overview)\b",
    re.IGNORECASE,
)


def _ensure_sentence(text: str) -> str:
    """Ensure a string ends with terminal punctuation."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return ""
    if cleaned[-1] in ".!?":
        return cleaned
    return f"{cleaned}."


def _clean_points(points: list[str]) -> list[str]:
    """Normalize bullet point strings and drop blank entries."""
    return [" ".join(point.split()) for point in points if isinstance(point, str) and point.strip()]


def _build_detailed_explanation(heading: str, points: list[str], topic: str) -> str:
    """Weave a section's key points into a beginner-friendly explanatory paragraph."""
    sentences = [_ensure_sentence(point) for point in points]
    if len(sentences) == 1:
        return (
            f"This section focuses on {heading.lower()} within {topic}. "
            f"Specifically, {sentences[0][0].lower()}{sentences[0][1:]}"
            if len(sentences[0]) > 1
            else f"This section focuses on {heading.lower()} within {topic}. {sentences[0]}"
        )

    lead = f"In **{heading}**, the core concept begins with the idea that "
    first = sentences[0]
    first_body = f"{first[0].lower()}{first[1:]}" if len(first) > 1 and not first[:2].isupper() else first
    middle = " ".join(sentences[1:])
    return (
        f"{lead}{first_body} {middle} "
        f"Understanding these details clarifies how {heading.lower()} supports the overall topic of {topic}."
    )


def _render_markdown(
    *,
    title: str,
    question: str,
    style: WritingStyle,
    overview: str,
    sections: list[StudySection],
    takeaways: list[str],
    conclusion: str,
    instructions: str,
) -> str:
    """Format StudyNotes into clean, readable Markdown."""
    if style is WritingStyle.SUMMARY:
        lines: list[str] = [
            f"# {title} (Summary Notes)",
            "",
            f"> **Topic:** {question}",
        ]
        if instructions:
            lines.append(f"> **Writing Focus:** {instructions}")
        lines.extend(["", "## Quick Overview", overview, "", "## Key Concepts"])
        for section in sections:
            lines.extend([f"### {section.heading}", section.summary])
            for point in section.key_points:
                lines.append(f"- {point}")
            lines.append("")
        lines.extend(["## Key Takeaways"])
        for item in takeaways:
            lines.append(f"- {item}")
        lines.extend(["", "## Conclusion", conclusion])
        return "\n".join(lines)

    lines = [
        f"# {title} (Detailed Study Guide)",
        "",
        f"> **Study Question:** {question}",
    ]
    if instructions:
        lines.append(f"> **Writing Focus:** {instructions}")
    lines.extend(["", "## Overview", overview, ""])

    for idx, section in enumerate(sections, start=1):
        lines.extend([f"## {idx}. {section.heading}", section.summary, ""])
        if section.detailed_explanation:
            lines.extend([section.detailed_explanation, ""])
        lines.append("### Key Points")
        for point in section.key_points:
            lines.append(f"- {point}")
        lines.append("")

    lines.append("## Review Takeaways")
    for item in takeaways:
        lines.append(f"- {item}")
    lines.extend(["", "## Conclusion", conclusion])
    return "\n".join(lines)


def _parse_report_from_context(task: str, context: str) -> ResearchReport:
    """Convert Markdown or plain-text research context into a ResearchReport."""
    title = ""
    request_summary = ""
    sections: list[ResearchSection] = []
    conclusion_lines: list[str] = []

    current_heading: str | None = None
    current_points: list[str] = []
    in_conclusion = False

    def flush_section() -> None:
        nonlocal current_heading, current_points
        if current_heading and current_points:
            sections.append(ResearchSection(heading=current_heading, key_points=list(current_points)))
        current_heading = None
        current_points = []

    for raw_line in context.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("# ") and not title:
            title = line[2:].strip()
            continue
        if line.lower().startswith("**request understanding:**"):
            request_summary = line.split(":**", 1)[1].strip()
            continue
        if line.startswith("## "):
            flush_section()
            heading_text = line[3:].strip()
            if heading_text.lower() == "conclusion":
                in_conclusion = True
            else:
                in_conclusion = False
                current_heading = heading_text
            continue
        if in_conclusion:
            cleaned = line[2:].strip() if line.startswith(("- ", "* ")) else line
            conclusion_lines.append(cleaned)
            continue
        if line.startswith(("- ", "* ")):
            point = line[2:].strip()
            if point:
                if current_heading is None:
                    current_heading = "Key Findings"
                current_points.append(point)
            continue
        if current_heading is not None:
            current_points.append(line)
        elif not request_summary:
            request_summary = line
        else:
            if current_heading is None:
                current_heading = "Key Study Notes"
            current_points.append(line)

    flush_section()

    if not sections:
        plain_points = [
            " ".join((raw.strip()[2:] if raw.strip().startswith(("- ", "* ")) else raw.strip()).split())
            for raw in context.splitlines()
            if raw.strip() and not raw.strip().startswith("#")
        ]
        if not plain_points:
            raise InvalidReportError("Research context does not contain any usable facts to write from.")
        sections = [ResearchSection(heading="Core Concepts", key_points=plain_points)]

    final_title = title or f"Study Notes: {task}"
    final_summary = request_summary or f"Study material prepared for: {task}"
    final_conclusion = (
        " ".join(conclusion_lines).strip()
        or f"Reviewing these sections covers the essential points for: {final_title}."
    )

    return ResearchReport(
        question=task,
        title=final_title,
        request_summary=final_summary,
        sections=sections,
        conclusion=final_conclusion,
        mode="parsed_context",
        model="local_structured",
    )


class LocalWriterProvider:
    """Built-in Python study-note formatter supporting summaries and detailed guides."""

    mode = "local_structured"

    def _build_section(
        self,
        section: ResearchSection,
        style: WritingStyle,
        topic: str,
    ) -> StudySection:
        cleaned_points = _clean_points(section.key_points)
        if style is WritingStyle.SUMMARY:
            condensed = cleaned_points[:MAX_SUMMARY_POINTS_PER_SECTION]
            lead_point = _ensure_sentence(condensed[0])
            return StudySection(
                heading=section.heading.strip(),
                summary=f"Core focus: {lead_point}",
                key_points=condensed,
                detailed_explanation="",
            )

        explanation = _build_detailed_explanation(section.heading.strip(), cleaned_points, topic)
        return StudySection(
            heading=section.heading.strip(),
            summary=f"Detailed breakdown of {section.heading.strip()} ({len(cleaned_points)} key points):",
            key_points=cleaned_points,
            detailed_explanation=explanation,
        )

    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        """Transform a validated ResearchReport into structured StudyNotes and Markdown."""
        topic = report.title.strip()
        sections = [self._build_section(section, style, topic) for section in report.sections]

        if style is WritingStyle.SUMMARY:
            overview = _ensure_sentence(report.request_summary)
            takeaways = [_ensure_sentence(section.key_points[0]) for section in sections]
        else:
            overview = (
                f"{_ensure_sentence(report.request_summary)} "
                f"These detailed notes break down \"{report.question}\" across {len(sections)} organized sections."
            )
            takeaways = [
                f"{section.heading}: {_ensure_sentence(section.key_points[0])}"
                for section in sections
            ]

        conclusion = _ensure_sentence(report.conclusion)
        markdown = _render_markdown(
            title=topic,
            question=report.question,
            style=style,
            overview=overview,
            sections=sections,
            takeaways=takeaways,
            conclusion=conclusion,
            instructions=instructions,
        )

        return StudyNotes(
            question=report.question,
            title=topic,
            style=style,
            overview=overview,
            sections=sections,
            takeaways=takeaways,
            conclusion=conclusion,
            markdown=markdown,
            mode=self.mode,
        )


class WriterAgent:
    """Specialist agent that writes clear Markdown study notes from ResearchReport data."""

    role: AgentRole = AgentRole.WRITER
    description: str = (
        "Transforms structured research reports into clear study notes, concise summaries, "
        "and detailed Markdown explanations."
    )

    def __init__(self, provider: BaseWriterProvider | None = None) -> None:
        selected_provider = provider if provider is not None else LocalWriterProvider()
        if not isinstance(selected_provider, BaseWriterProvider):
            raise TypeError(
                "provider must implement generate_study_notes(report, style, instructions) -> StudyNotes."
            )
        self.provider: BaseWriterProvider = selected_provider

    def validate_report(self, report: ResearchReport) -> ResearchReport:
        """Ensure the incoming ResearchReport contains valid, non-empty content."""
        if not isinstance(report, ResearchReport):
            raise InvalidReportError("Input must be a ResearchReport instance.")
        if not report.question.strip() or not report.title.strip() or not report.conclusion.strip():
            raise InvalidReportError("ResearchReport must include a question, title, and conclusion.")
        if not report.request_summary.strip():
            raise InvalidReportError("ResearchReport must include a request_summary.")
        if not report.sections:
            raise InvalidReportError("ResearchReport must include at least one section.")

        cleaned_sections: list[ResearchSection] = []
        for section in report.sections:
            if not isinstance(section, ResearchSection) or not section.heading.strip():
                raise InvalidReportError("Each research section must have a non-empty heading.")
            cleaned_points = _clean_points(section.key_points)
            if not cleaned_points:
                raise InvalidReportError(
                    f"Section '{section.heading}' must contain at least one non-empty key point."
                )
            cleaned_sections.append(
                ResearchSection(heading=section.heading.strip(), key_points=cleaned_points)
            )

        return ResearchReport(
            question=" ".join(report.question.split()),
            title=" ".join(report.title.split()),
            request_summary=" ".join(report.request_summary.split()),
            sections=cleaned_sections,
            conclusion=" ".join(report.conclusion.split()),
            mode=report.mode,
            model=report.model,
            sources=list(report.sources),
            knowledge_basis=report.knowledge_basis,
            web_search_used=bool(report.web_search_used),
            sources_opened_verified=bool(report.sources_opened_verified),
            source_verification_note=report.source_verification_note,
        )

    def validate_style(self, style: WritingStyle | str) -> WritingStyle:
        """Validate and normalize the requested writing style."""
        if isinstance(style, WritingStyle):
            return style
        if isinstance(style, str):
            normalized = style.strip().lower()
            for candidate in WritingStyle:
                if candidate.value == normalized:
                    return candidate
        raise InvalidWritingStyleError(
            f"Unsupported writing style '{style}'. Choose 'summary' or 'detailed'."
        )

    def validate_instructions(self, instructions: str) -> str:
        """Validate optional writing focus instructions."""
        if not isinstance(instructions, str):
            raise InvalidReportError("Instructions must be a text string.")
        normalized = " ".join(instructions.split())
        if len(normalized) > MAX_INSTRUCTIONS_LENGTH:
            raise InvalidReportError(
                f"Instructions are too long. Please keep them under {MAX_INSTRUCTIONS_LENGTH} characters."
            )
        return normalized

    def write_notes(
        self,
        report: ResearchReport,
        style: WritingStyle | str = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        """Generate structured StudyNotes (and Markdown) from a ResearchReport."""
        validated_report = self.validate_report(report)
        validated_style = self.validate_style(style)
        cleaned_instructions = self.validate_instructions(instructions)

        try:
            notes = self.provider.generate_study_notes(
                validated_report,
                style=validated_style,
                instructions=cleaned_instructions,
            )
        except (InvalidReportError, InvalidWritingStyleError, WritingGenerationError):
            raise
        except Exception as exc:
            raise WritingGenerationError("Failed to generate study notes from research report.") from exc

        if not isinstance(notes, StudyNotes):
            raise WritingGenerationError("Writer provider returned an invalid StudyNotes object.")
        if not notes.title.strip() or not notes.sections or not notes.markdown.strip():
            raise WritingGenerationError("Generated StudyNotes are missing required content or Markdown.")

        return notes

    def write_markdown(
        self,
        report: ResearchReport,
        style: WritingStyle | str = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> str:
        """Convenience helper returning only the Markdown output string."""
        return self.write_notes(report, style=style, instructions=instructions).to_markdown()

    def run(self, task: str, context: str = "") -> str:
        """Execute a Team Manager workflow step using research output in context."""
        cleaned_task = validate_question_text(task)
        if not isinstance(context, str) or not context.strip():
            raise InvalidReportError(
                "WriterAgent.run requires research findings or report Markdown in context."
            )

        inferred_style = (
            WritingStyle.SUMMARY
            if _SUMMARY_TASK_PATTERN.search(cleaned_task)
            else WritingStyle.DETAILED
        )
        parsed_report = _parse_report_from_context(cleaned_task, context)
        return self.write_markdown(
            parsed_report,
            style=inferred_style,
            instructions=cleaned_task,
        )
