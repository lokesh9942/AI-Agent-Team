"""Interfaces for planners and future specialist agents.

Keeping these interfaces separate makes it easy to swap the local rule-based
logic for the Gemini API later without changing TeamManagerAgent or FastAPI routes.
"""

from typing import Protocol, runtime_checkable

from app.agents.models import AgentRole, TeamPlan


@runtime_checkable
class BasePlanner(Protocol):
    """Contract that any planning strategy (rule-based or Gemini) must follow."""

    def plan(self, question: str) -> TeamPlan:
        """Analyze a validated question and return a multi-agent workflow plan."""
        ...


@runtime_checkable
class BaseSpecialistAgent(Protocol):
    """Contract for future specialist agents (Research, Writer, Reviewer)."""

    role: AgentRole
    description: str

    def run(self, task: str, context: str = "") -> str:
        """Execute a workflow step using optional context from earlier steps."""
        ...
