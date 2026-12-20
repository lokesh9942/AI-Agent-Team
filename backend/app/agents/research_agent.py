"""Research Agent that produces structured study reports using a configurable AI provider."""

from app.agents.base import BaseResearchProvider
from app.agents.models import (
    AgentRole,
    InvalidQuestionError,
    MissingAPIKeyError,
    ModelUnavailableError,
    ResearchGenerationError,
    ResearchReport,
    validate_question_text,
)
from app.core.config import Settings
from app.services.gemini_client import GeminiResearchProvider

MAX_CONTEXT_LENGTH = 4000


class ResearchAgent:
    """Specialist agent that turns a research question into a structured report."""

    role: AgentRole = AgentRole.RESEARCH
    description: str = (
        "Understands research questions and creates structured reports with headings, "
        "key points, and a conclusion."
    )

    def __init__(
        self,
        provider: BaseResearchProvider | None = None,
        settings: Settings | None = None,
    ) -> None:
        selected_provider = provider if provider is not None else GeminiResearchProvider(settings=settings)
        if not isinstance(selected_provider, BaseResearchProvider):
            raise TypeError(
                "provider must implement generate_research(question: str, context: str = '') -> ResearchReport."
            )
        self.provider: BaseResearchProvider = selected_provider

    def validate_question(self, question: str) -> str:
        """Validate and normalize the incoming research question."""
        return validate_question_text(question)

    def validate_context(self, context: str) -> str:
        """Validate and normalize optional context passed by the Team Manager."""
        if not isinstance(context, str):
            raise InvalidQuestionError("Context must be a text string.")
        normalized = " ".join(context.split())
        if len(normalized) > MAX_CONTEXT_LENGTH:
            raise InvalidQuestionError(
                f"Context is too long. Please keep it under {MAX_CONTEXT_LENGTH} characters."
            )
        return normalized

    def research(self, question: str, context: str = "") -> ResearchReport:
        """Generate and validate a structured research report for the given question."""
        cleaned_question = self.validate_question(question)
        cleaned_context = self.validate_context(context)

        try:
            report = self.provider.generate_research(cleaned_question, context=cleaned_context)
        except (
            InvalidQuestionError,
            MissingAPIKeyError,
            ModelUnavailableError,
            ResearchGenerationError,
        ):
            raise
        except Exception as exc:
            raise ResearchGenerationError("Unexpected error while running the Research Agent.") from exc

        if not isinstance(report, ResearchReport):
            raise ResearchGenerationError("Research provider returned an invalid report type.")
        if (
            not report.title.strip()
            or not report.request_summary.strip()
            or not report.sections
            or not report.conclusion.strip()
        ):
            raise ResearchGenerationError(
                "Research report is missing a title, request summary, sections, or conclusion."
            )

        seen_headings: set[str] = set()
        for section in report.sections:
            heading = section.heading.strip()
            if not heading or not any(p.strip() for p in section.key_points):
                raise ResearchGenerationError(
                    "Each research section must include a heading and at least one non-empty key point."
                )
            lowered_h = heading.lower()
            if lowered_h in seen_headings:
                raise ResearchGenerationError(
                    f"Research report contains duplicate section heading '{heading}'."
                )
            seen_headings.add(lowered_h)

        return report

    def run(self, task: str, context: str = "") -> str:
        """Execute a Team Manager workflow step and return formatted Markdown text."""
        return self.research(task, context=context).to_markdown()
