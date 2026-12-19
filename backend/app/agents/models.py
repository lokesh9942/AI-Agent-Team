"""Data models and custom exceptions for the Team Manager Agent."""

from dataclasses import dataclass, field
from enum import Enum


class AgentRole(str, Enum):
    """Specialist roles available in the AI Agent Team."""

    RESEARCH = "research"
    WRITER = "writer"
    REVIEWER = "reviewer"


class TeamManagerError(Exception):
    """Base exception for errors raised by the Team Manager Agent."""


class InvalidQuestionError(TeamManagerError):
    """Raised when the user question is missing, empty, or invalid."""


class AgentPlanningError(TeamManagerError):
    """Raised when creating an agent workflow plan fails unexpectedly."""


@dataclass(frozen=True)
class WorkflowStep:
    """One ordered step assigned to a specialist agent."""

    step_number: int
    agent: AgentRole
    task: str
    depends_on: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class TeamPlan:
    """Complete routing decision and multi-agent workflow for a user question."""

    question: str
    primary_agent: AgentRole
    intent: str
    workflow: list[WorkflowStep]
    reasoning: str
    mode: str = "rule_based"
