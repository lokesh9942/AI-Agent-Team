"""Team Manager Agent that classifies requests and dynamically selects specialist workflows."""

import re

from app.agents.base import BasePlanner
from app.agents.models import (
    MAX_QUESTION_LENGTH,
    MIN_QUESTION_LENGTH,
    AgentPlanningError,
    AgentRole,
    InvalidQuestionError,
    InvalidWorkflowTypeError,
    TaskType,
    TeamPlan,
    WorkflowStep,
    WorkflowType,
    validate_question_text,
)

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
        "Routed primarily to the Research Agent to gather accurate facts, followed by the selected downstream specialists.",
        (
            (AgentRole.RESEARCH, "Gather key facts, concepts, and background for: {question}", []),
            (AgentRole.WRITER, "Organize the research findings into clear, beginner-friendly study notes.", [1]),
            (AgentRole.REVIEWER, "Check the study notes for clarity, completeness, relevance, and organization.", [2]),
        ),
    ),
    AgentRole.WRITER: (
        "content_writing",
        "Routed primarily to the Writer Agent to create structured study material, supported by Research and optional Review.",
        (
            (AgentRole.RESEARCH, "Collect essential facts and examples needed for: {question}", []),
            (AgentRole.WRITER, "Draft well-structured study content fulfilling: {question}", [1]),
            (AgentRole.REVIEWER, "Review the draft for clarity, completeness, relevance, and organization.", [2]),
        ),
    ),
    AgentRole.REVIEWER: (
        "review_and_feedback",
        "Routed primarily to the Reviewer Agent to evaluate and improve material, backed by Research and Writer steps.",
        (
            (AgentRole.RESEARCH, "Gather background concepts and references relevant to: {question}", []),
            (AgentRole.REVIEWER, "Review the work for gaps, repetition, structure, and clarity.", [1]),
            (AgentRole.WRITER, "Prepare improved phrasing or revisions based on the review feedback.", [1, 2]),
        ),
    ),
}

_WORKFLOW_AGENTS: dict[WorkflowType, tuple[AgentRole, ...]] = {
    WorkflowType.RESEARCH_ONLY: (AgentRole.RESEARCH,),
    WorkflowType.RESEARCH_AND_WRITING: (AgentRole.RESEARCH, AgentRole.WRITER),
    WorkflowType.RESEARCH_WRITING_REVIEW: (
        AgentRole.RESEARCH,
        AgentRole.WRITER,
        AgentRole.REVIEWER,
    ),
    WorkflowType.FULL_MULTI_AGENT: (
        AgentRole.RESEARCH,
        AgentRole.WRITER,
        AgentRole.REVIEWER,
    ),
}

_WORKFLOW_TO_TASK_TYPE: dict[WorkflowType, TaskType] = {
    WorkflowType.RESEARCH_ONLY: TaskType.FACT_LOOKUP,
    WorkflowType.RESEARCH_AND_WRITING: TaskType.STUDY_WRITING,
    WorkflowType.RESEARCH_WRITING_REVIEW: TaskType.GUIDED_STUDY,
    WorkflowType.FULL_MULTI_AGENT: TaskType.COMPREHENSIVE_STUDY,
}

# Explicit and heuristic phrase cues checked from most specific scope to general default.
_CLASSIFICATION_RULES: tuple[tuple[TaskType, WorkflowType, tuple[str, ...]], ...] = (
    (
        TaskType.FACT_LOOKUP,
        WorkflowType.RESEARCH_ONLY,
        (
            "research only",
            "just research",
            "only research",
            "fact lookup",
            "quick facts",
            "find facts",
            "look up facts",
            "list facts",
            "gather facts",
            "sources for",
            "sources on",
            "research report only",
        ),
    ),
    (
        TaskType.STUDY_WRITING,
        WorkflowType.RESEARCH_AND_WRITING,
        (
            "without review",
            "no review",
            "skip review",
            "writing only",
            "notes only",
            "research and write",
            "research + write",
            "flashcards",
            "cheat sheet",
            "draft only",
            "quick notes",
            "make notes",
            "take notes",
            "create notes",
        ),
    ),
    (
        TaskType.COMPREHENSIVE_STUDY,
        WorkflowType.FULL_MULTI_AGENT,
        (
            "full workflow",
            "full multi-agent",
            "complete workflow",
            "thorough",
            "comprehensive",
            "polish",
            "with revisions",
            "deep dive",
        ),
    ),
    (
        TaskType.GUIDED_STUDY,
        WorkflowType.RESEARCH_WRITING_REVIEW,
        (
            "single pass",
            "no revision",
            "without revision",
            "research, write, and review",
            "research write and review",
            "write and review",
            "summarize",
            "summary",
            "study guide",
            "review",
            "proofread",
            "critique",
            "check my",
            "feedback",
            "evaluate",
        ),
    ),
)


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


def _contains_any_phrase(lowered_question: str, phrases: tuple[str, ...]) -> list[str]:
    """Return matching boundary-aware phrases found in the question."""
    matches: list[str] = []
    for phrase in phrases:
        escaped = re.escape(phrase)
        if re.search(rf"(?<!\w){escaped}(?!\w)", lowered_question):
            matches.append(phrase)
    return matches


def _build_filtered_workflow(
    primary_agent: AgentRole,
    question: str,
    workflow_type: WorkflowType,
) -> tuple[list[WorkflowStep], list[AgentRole]]:
    """Build workflow steps containing only the agents selected for workflow_type."""
    allowed = set(_WORKFLOW_AGENTS[workflow_type])
    _, _, step_specs = _WORKFLOW_TEMPLATES[primary_agent]

    old_to_new_step: dict[int, int] = {}
    workflow: list[WorkflowStep] = []
    selected_agents: list[AgentRole] = []

    for orig_index, (agent, task_template, orig_deps) in enumerate(step_specs, start=1):
        if agent not in allowed:
            continue
        new_index = len(workflow) + 1
        old_to_new_step[orig_index] = new_index
        mapped_deps = [old_to_new_step[dep] for dep in orig_deps if dep in old_to_new_step]
        workflow.append(
            WorkflowStep(
                step_number=new_index,
                agent=agent,
                task=task_template.format(question=question),
                depends_on=mapped_deps,
            )
        )
        selected_agents.append(agent)

    return workflow, selected_agents


class RuleBasedPlanner:
    """Built-in Python planner classifying task types and selecting minimal needed agents."""

    mode = "rule_based"

    def classify_task(self, question: str) -> tuple[TaskType, WorkflowType, list[str]]:
        """Classify a study/research request into TaskType and WorkflowType."""
        lowered = question.lower()
        for task_type, workflow_type, phrases in _CLASSIFICATION_RULES:
            matches = _contains_any_phrase(lowered, phrases)
            if matches:
                return task_type, workflow_type, matches

        return (
            TaskType.COMPREHENSIVE_STUDY,
            WorkflowType.FULL_MULTI_AGENT,
            [],
        )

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

    def plan(self, question: str, workflow_type: WorkflowType | None = None) -> TeamPlan:
        """Create a tailored workflow containing only the specialists needed for the task."""
        primary_agent, reasoning = self.identify_specialist(question)
        intent, _, _ = _WORKFLOW_TEMPLATES[primary_agent]

        if workflow_type is not None:
            resolved_workflow_type = workflow_type
            task_type = _WORKFLOW_TO_TASK_TYPE[workflow_type]
            selection_note = f"Workflow type explicitly set to '{workflow_type.value}'."
        else:
            task_type, resolved_workflow_type, task_cues = self.classify_task(question)
            if task_cues:
                cues_text = ", ".join(f"'{cue}'" for cue in task_cues)
                selection_note = (
                    f"Classified as '{task_type.value}' -> '{resolved_workflow_type.value}' "
                    f"(cues: {cues_text})."
                )
            else:
                selection_note = (
                    f"Classified as '{task_type.value}' -> '{resolved_workflow_type.value}'."
                )

        # If a request is research-only, Research is naturally the primary agent.
        effective_primary = (
            AgentRole.RESEARCH
            if resolved_workflow_type is WorkflowType.RESEARCH_ONLY
            else primary_agent
        )
        workflow, selected_agents = _build_filtered_workflow(
            effective_primary,
            question,
            resolved_workflow_type,
        )

        return TeamPlan(
            question=question,
            primary_agent=effective_primary,
            intent=intent,
            workflow=workflow,
            reasoning=f"{reasoning} {selection_note}",
            mode=self.mode,
            task_type=task_type,
            workflow_type=resolved_workflow_type,
            selected_agents=selected_agents,
        )


class TeamManagerAgent:
    """Coordinates user questions and assigns a dynamic workflow across specialist agents."""

    def __init__(self, planner: BasePlanner | None = None) -> None:
        selected_planner = planner if planner is not None else RuleBasedPlanner()
        if not isinstance(selected_planner, BasePlanner):
            raise TypeError("planner must implement a plan(question: str) -> TeamPlan method.")
        self.planner: BasePlanner = selected_planner

    def validate_question(self, question: str) -> str:
        """Validate and normalize a user's research or study question."""
        return validate_question_text(question)

    def validate_workflow_type(self, workflow_type: WorkflowType | str) -> WorkflowType:
        """Validate and normalize an explicit workflow_type value."""
        if isinstance(workflow_type, WorkflowType):
            return workflow_type
        if isinstance(workflow_type, str):
            normalized = workflow_type.strip().lower()
            for candidate in WorkflowType:
                if candidate.value == normalized:
                    return candidate
        valid_values = ", ".join(item.value for item in WorkflowType)
        raise InvalidWorkflowTypeError(
            f"Unsupported workflow_type '{workflow_type}'. Choose one of: {valid_values}."
        )

    def identify_specialist(self, question: str) -> AgentRole:
        """Return the primary specialist agent needed for the given question."""
        return self.create_plan(question).primary_agent

    def _apply_workflow_override(self, plan: TeamPlan, workflow_type: WorkflowType) -> TeamPlan:
        """Filter an existing TeamPlan to only the specialists in workflow_type."""
        allowed = set(_WORKFLOW_AGENTS[workflow_type])
        effective_primary = (
            AgentRole.RESEARCH
            if workflow_type is WorkflowType.RESEARCH_ONLY
            else plan.primary_agent
        )
        filtered_steps: list[WorkflowStep] = []
        old_to_new: dict[int, int] = {}
        selected_agents: list[AgentRole] = []

        for step in plan.workflow:
            if step.agent not in allowed:
                continue
            new_num = len(filtered_steps) + 1
            old_to_new[step.step_number] = new_num
            filtered_steps.append(
                WorkflowStep(
                    step_number=new_num,
                    agent=step.agent,
                    task=step.task,
                    depends_on=[old_to_new[d] for d in step.depends_on if d in old_to_new],
                )
            )
            selected_agents.append(step.agent)

        if not filtered_steps:
            filtered_steps, selected_agents = _build_filtered_workflow(
                effective_primary,
                plan.question,
                workflow_type,
            )

        return TeamPlan(
            question=plan.question,
            primary_agent=effective_primary,
            intent=plan.intent,
            workflow=filtered_steps,
            reasoning=f"{plan.reasoning} Applied workflow '{workflow_type.value}'.",
            mode=plan.mode,
            task_type=_WORKFLOW_TO_TASK_TYPE[workflow_type],
            workflow_type=workflow_type,
            selected_agents=selected_agents,
        )

    def create_plan(
        self,
        question: str,
        workflow_type: WorkflowType | str | None = None,
    ) -> TeamPlan:
        """Validate inputs and prepare a dynamically sized multi-agent team workflow."""
        cleaned_question = self.validate_question(question)
        resolved_override = (
            self.validate_workflow_type(workflow_type)
            if workflow_type is not None
            else None
        )

        try:
            if resolved_override is not None and isinstance(self.planner, RuleBasedPlanner):
                plan = self.planner.plan(cleaned_question, workflow_type=resolved_override)
            else:
                plan = self.planner.plan(cleaned_question)
        except InvalidQuestionError:
            raise
        except Exception as exc:
            raise AgentPlanningError("Failed to prepare an agent workflow plan.") from exc

        if not isinstance(plan, TeamPlan) or not plan.workflow:
            raise AgentPlanningError("Planner returned an empty or invalid workflow plan.")

        if resolved_override is not None and plan.workflow_type is not resolved_override:
            plan = self._apply_workflow_override(plan, resolved_override)

        return plan
