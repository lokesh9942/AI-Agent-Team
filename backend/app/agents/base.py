"""Interfaces for planners, research providers, and specialist agents.

Keeping these interfaces separate makes it easy to swap implementations (such
as rule-based vs Gemini, or mocked providers in unit tests) without changing
TeamManagerAgent, ResearchAgent, or FastAPI routes.
"""

from typing import Protocol, runtime_checkable

from app.agents.models import (
    AgentRole,
    ResearchReport,
    ResearchSource,
    ReviewReport,
    StudyNotes,
    TeamPlan,
    WritingStyle,
)


@runtime_checkable
class BasePlanner(Protocol):
    """Contract that any planning strategy (rule-based or Gemini) must follow."""

    def plan(self, question: str) -> TeamPlan:
        """Analyze a validated question and return a multi-agent workflow plan."""
        ...


@runtime_checkable
class BaseSearchProvider(Protocol):
    """Contract for retrieving validated web sources for a research query."""

    def search(self, query: str, max_results: int | None = None) -> list[ResearchSource]:
        """Search the web and return validated, deduplicated source references."""
        ...


@runtime_checkable
class BaseResearchProvider(Protocol):
    """Contract for generating a structured ResearchReport from a question."""

    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        """Research a validated question and return a structured report."""
        ...


@runtime_checkable
class BaseWriterProvider(Protocol):
    """Contract for converting a ResearchReport into structured study notes."""

    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        """Turn a validated ResearchReport into structured StudyNotes."""
        ...


@runtime_checkable
class BaseReviewerProvider(Protocol):
    """Contract for reviewing a ResearchReport or StudyNotes object."""

    def generate_review(
        self,
        target: ResearchReport | StudyNotes,
        focus: str = "",
    ) -> ReviewReport:
        """Evaluate a ResearchReport or StudyNotes and return a ReviewReport."""
        ...


@runtime_checkable
class BaseSpecialistAgent(Protocol):
    """Contract for specialist agents (Research, Writer, Reviewer)."""

    role: AgentRole
    description: str

    def run(self, task: str, context: str = "") -> str:
        """Execute a workflow step using optional context from earlier steps."""
        ...
