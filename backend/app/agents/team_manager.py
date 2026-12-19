"""Team Manager Agent that classifies study questions and prepares 3-agent workflows."""

import re

from app.agents.base import BasePlanner
from app.agents.models import (
    AgentPlanningError,
    AgentRole,
    InvalidQuestionError,
    TeamPlan,
    WorkflowStep,
)

MIN_QUESTION_LENGTH = 3
MAX_QUESTION_LENGTH = 2000

_ROLE_KEYWORDS: dict[AgentRole, tuple[str, ...]] = {
    AgentRole.REVIEWER: (
        "review",
        "proofread",
        "critique",
        "feedback",
        "fact check",
        "fact-check",
        "check my",
        "improve my",
        "fix my",
        "evaluate",
        "grade",
        "assess",
        "verify",
    ),
    AgentRole.WRITER: (
        "write",
        "draft",
        "summarize",
        "summary",
        "study guide",
        "outline",
        "flashcards",
        "make notes",
        "take notes",
        "create notes",
        "study notes",
        "essay",
        "rewrite",
        "paraphrase",
        "cheat sheet",
    ),
    AgentRole.RESEARCH: (
        "research",
        "what is",
        "what are",
        "how does",
        "how do",
        "why does",
        "why is",
        "find",
        "compare",
        "explain",
        "sources",
        "history of",
        "overview",
        "learn about",
        "tell me about",
    ),
}

_PRIORITY_ORDER: tuple[AgentRole, ...] = (
    AgentRole.REVIEWER,
    AgentRole.WRITER,
    AgentRole.RESEARCH,
)

# Each template entry holds: (intent, reasoning, [(agent, task_template, depends_on), ...])
_WORKFLOW_TEMPLATES: dict[
    AgentRole,
    tuple[str, str, tuple[tuple[AgentRole, str, list[int]], ...]],
] = {
    AgentRole.RESEARCH: (
        "research_and_study",
        "Routed primarily to the Research Agent to gather accurate facts, followed by the Writer and Reviewer agents to create polished study material.",
        (
            (AgentRole.RESEARCH, "Gather key facts, concepts, and background for: {question}", []),
            (AgentRole.WRITER, "Organize the research findings into clear, beginner-friendly study notes.", [1]),
            (AgentRole.REVIEWER, "Check the study notes for accuracy, completeness, and clarity.", [2]),
        ),
    ),
    AgentRole.WRITER: (
        "content_writing",
        "Routed primarily to the Writer Agent to create structured study material, supported by Research first and Reviewer at the end.",
        (
            (AgentRole.RESEARCH, "Collect essential facts and examples needed for: {question}", []),
            (AgentRole.WRITER, "Draft well-structured study content fulfilling: {question}", [1]),
            (AgentRole.REVIEWER, "Proofread and verify the draft for clarity and factual accuracy.", [2]),
        ),
    ),
    AgentRole.REVIEWER: (
        "review_and_feedback",
        "Routed primarily to the Reviewer Agent to evaluate and improve existing material, backed by Research verification and Writer revisions.",
        (
            (AgentRole.RESEARCH, "Verify background facts and key references relevant to: {question}", []),
            (AgentRole.REVIEWER, "Review the work for factual accuracy, gaps, structure, and clarity.", [1]),
            (AgentRole.WRITER, "Prepare improved phrasing or revisions based on the review feedback.", [1, 2]),
        ),
    ),
}


def _score_role(lowered_question: str, phrases: tuple[str, ...]) -> tuple[int, list[str]]:
    """Score how strongly a question matches a specialist role's keywords."""
    score = 0
    matched: list[str] = []
    for phrase in phrases:
        escaped = re.escape(phrase)
        if re.search(rf"\b{escaped}\b", lowered_question):
            score += 1
            matched.append(phrase)
            # Leading action words (e.g. "Write ..." or "Review ...") carry extra weight.
            if re.match(rf"^{escaped}\b", lowered_question):
                score += 2
    return score, matched


class RuleBasedPlanner:
    """Simple built-in Python planner used before Gemini API integration."""

    mode = "rule_based"

    def identify_specialist(self, question: str) -> tuple[AgentRole, str]:
        """Choose the primary specialist agent using keyword and intent signals."""
        lowered = question.lower()
        scores: dict[AgentRole, int] = {}
        matched_terms: dict[AgentRole, list[str]] = {}

        for role in _PRIORITY_ORDER:
            score, matched = _score_role(lowered, _ROLE_KEYWORDS[role])
            scores[role] = score
            matched_terms[role] = matched

        best_role = max(_PRIORITY_ORDER, key=lambda role: scores[role])
        if scores[best_role] == 0:
            return (
                AgentRole.RESEARCH,
                "Defaulted to the Research Agent because the question asks about a topic without a specific writing or review request.",
            )

        terms_text = ", ".join(f"'{term}'" for term in matched_terms[best_role])
        base_reasoning = _WORKFLOW_TEMPLATES[best_role][1]
        return best_role, f"{base_reasoning} (Matched signals: {terms_text}.)"

    def plan(self, question: str) -> TeamPlan:
        """Create a 3-step workflow involving Research, Writer, and Reviewer agents."""
        primary_agent, reasoning = self.identify_specialist(question)
        intent, _, step_specs = _WORKFLOW_TEMPLATES[primary_agent]

        workflow = [
            WorkflowStep(
                step_number=index,
                agent=agent,
                task=task_template.format(question=question),
                depends_on=list(depends_on),
            )
            for index, (agent, task_template, depends_on) in enumerate(step_specs, start=1)
        ]

        return TeamPlan(
            question=question,
            primary_agent=primary_agent,
            intent=intent,
            workflow=workflow,
            reasoning=reasoning,
            mode=self.mode,
        )


class TeamManagerAgent:
    """Coordinates user questions and assigns a workflow across specialist agents."""

    def __init__(self, planner: BasePlanner | None = None) -> None:
        selected_planner = planner if planner is not None else RuleBasedPlanner()
        if not isinstance(selected_planner, BasePlanner):
            raise TypeError("planner must implement a plan(question: str) -> TeamPlan method.")
        self.planner: BasePlanner = selected_planner

    def validate_question(self, question: str) -> str:
        """Validate and normalize a user's research or study question."""
        if not isinstance(question, str):
            raise InvalidQuestionError("Question must be a text string.")

        normalized = " ".join(question.split())
        if not normalized:
            raise InvalidQuestionError("Question cannot be empty.")

        if len(normalized) < MIN_QUESTION_LENGTH or not any(ch.isalnum() for ch in normalized):
            raise InvalidQuestionError(
                f"Please enter a meaningful question with at least {MIN_QUESTION_LENGTH} characters."
            )

        if len(normalized) > MAX_QUESTION_LENGTH:
            raise InvalidQuestionError(
                f"Question is too long. Please keep it under {MAX_QUESTION_LENGTH} characters."
            )

        return normalized

    def identify_specialist(self, question: str) -> AgentRole:
        """Return the primary specialist agent needed for the given question."""
        return self.create_plan(question).primary_agent

    def create_plan(self, question: str) -> TeamPlan:
        """Validate the question and prepare the multi-agent team workflow."""
        cleaned_question = self.validate_question(question)
        try:
            plan = self.planner.plan(cleaned_question)
        except InvalidQuestionError:
            raise
        except Exception as exc:
            raise AgentPlanningError("Failed to prepare an agent workflow plan.") from exc

        if not isinstance(plan, TeamPlan) or not plan.workflow:
            raise AgentPlanningError("Planner returned an empty or invalid workflow plan.")

        return plan
