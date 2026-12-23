"""Central Multi-Agent Orchestrator with dynamic workflow routing, progress tracking, and recovery."""

import inspect
import re
from collections.abc import Callable

from app.agents.models import (
    DEFAULT_VERIFICATION_DISCLAIMER,
    AgentRole,
    EmptySearchResultsError,
    InvalidQuestionError,
    InvalidWorkflowTypeError,
    InvalidWritingStyleError,
    GeminiRateLimitError,
    MissingAPIKeyError,
    MissingSearchAPIKeyError,
    ModelUnavailableError,
    ResearchReport,
    ReviewReport,
    SearchTimeoutError,
    StageStatus,
    StudyNotes,
    TaskType,
    TeamPlan,
    WebSearchError,
    WorkflowFinalOutput,
    WorkflowProgress,
    WorkflowResult,
    WorkflowStageStatus,
    WorkflowType,
    WritingStyle,
)
from app.agents.research_agent import ResearchAgent
from app.agents.reviewer_agent import LocalReviewerProvider, ReviewerAgent
from app.agents.team_manager import RuleBasedPlanner, TeamManagerAgent
from app.agents.writer_agent import MAX_INSTRUCTIONS_LENGTH, LocalWriterProvider, WriterAgent

DEFAULT_MAX_REVISIONS = 1
MAX_REVISIONS_LIMIT = 3
DEFAULT_MIN_QUALITY_SCORE = 80

ProgressCallback = Callable[[str, str, int], None]
StageObserver = Callable[[dict[str, object]], None]


def _notify_stage_observer(observer: StageObserver | None, event: dict[str, object]) -> None:
    """Forward a structured stage lifecycle event when a live observer is attached."""
    if observer is not None:
        observer(event)


def _serialize_team_plan(team_plan: TeamPlan) -> dict[str, object]:
    """Convert a TeamPlan into a JSON-serializable payload matching PlanResponse."""
    return {
        "question": team_plan.question,
        "primary_agent": team_plan.primary_agent.value,
        "intent": team_plan.intent,
        "reasoning": team_plan.reasoning,
        "mode": team_plan.mode,
        "task_type": team_plan.task_type.value,
        "workflow_type": team_plan.workflow_type.value,
        "selected_agents": [agent.value for agent in team_plan.selected_agents],
        "workflow": [
            {
                "step_number": step.step_number,
                "agent": step.agent.value,
                "task": step.task,
                "depends_on": list(step.depends_on),
            }
            for step in team_plan.workflow
        ],
    }


def _serialize_stage_status(stage: WorkflowStageStatus) -> dict[str, object]:
    """Convert a WorkflowStageStatus into a JSON-serializable event dictionary."""
    return {
        "stage": stage.stage,
        "agent_name": stage.agent_name,
        "status": stage.status.value,
        "selected": stage.selected,
        "attempts": stage.attempts,
        "detail": stage.detail,
    }

_SUMMARY_CUE_PATTERN = re.compile(
    r"\b(?:summary|summarize|brief|concise|recap|cheat sheet|highlights?|overview)\b",
    re.IGNORECASE,
)


def _get_step_task(plan: TeamPlan, role: AgentRole, fallback: str) -> str:
    """Look up the task assigned to a specialist role inside a TeamPlan."""
    for step in plan.workflow:
        if step.agent is role:
            return step.task
    return fallback


def _resolve_writing_style(
    question: str,
    writer_task: str,
    requested_style: WritingStyle | str | None,
    writer: WriterAgent,
) -> WritingStyle:
    """Choose explicit writing style or infer summary vs detailed from the request."""
    if requested_style is not None:
        return writer.validate_style(requested_style)
    if _SUMMARY_CUE_PATTERN.search(question) or _SUMMARY_CUE_PATTERN.search(writer_task):
        return WritingStyle.SUMMARY
    return WritingStyle.DETAILED


def _has_important_issues(review: ReviewReport, min_quality_score: int) -> bool:
    """Return True when quality falls below threshold or any high-severity issue exists."""
    if review.quality_score < min_quality_score:
        return True
    return any(issue.severity.strip().lower() == "high" for issue in review.issues)


def _build_revision_instructions(
    base_instructions: str,
    review: ReviewReport,
    revision_number: int,
) -> str:
    """Format reviewer issues and suggestions into bounded instructions for WriterAgent."""
    feedback_items: list[str] = []
    for issue in review.issues:
        if issue.severity.strip().lower() in ("high", "medium"):
            feedback_items.append(issue.message)
    for suggestion in review.suggestions:
        feedback_items.append(suggestion.action)

    feedback_text = " ".join(feedback_items[:4]).strip()
    combined = (
        f"{base_instructions} Revision {revision_number} - address feedback: {feedback_text}"
        if feedback_text
        else f"{base_instructions} Revision {revision_number} - improve clarity and completeness."
    )
    normalized = " ".join(combined.split())
    if len(normalized) > MAX_INSTRUCTIONS_LENGTH:
        return normalized[: MAX_INSTRUCTIONS_LENGTH - 3].rstrip() + "..."
    return normalized


def _classify_research_error(exc: Exception) -> tuple[str, str]:
    """Return (error_code, recovery_hint) for a ResearchAgent exception."""
    if isinstance(exc, MissingAPIKeyError):
        return (
            "missing_api_key",
            "Add a valid GEMINI_API_KEY to .env and retry the workflow.",
        )
    if isinstance(exc, MissingSearchAPIKeyError):
        return (
            "missing_search_api_key",
            "Add a valid TAVILY_API_KEY to .env or disable web search and retry.",
        )
    if isinstance(exc, SearchTimeoutError):
        return (
            "search_timeout",
            "Web search timed out. Check network connectivity or increase WEB_SEARCH_TIMEOUT_SECONDS.",
        )
    if isinstance(exc, EmptySearchResultsError):
        return (
            "empty_search_results",
            "Web search returned no usable sources. Try rephrasing the question.",
        )
    if isinstance(exc, WebSearchError):
        return (
            "web_search_failed",
            "Check TAVILY_API_KEY and network connectivity, then retry.",
        )
    if isinstance(exc, ModelUnavailableError):
        return (
            "model_unavailable",
            "Check GEMINI_MODEL in .env and ensure your Gemini API key can access that model.",
        )
    if isinstance(exc, GeminiRateLimitError):
        return (
            "rate_limit_exceeded",
            "Wait for Gemini quota reset or switch GEMINI_MODEL in .env and retry.",
        )
    if isinstance(exc, InvalidQuestionError):
        return (
            "invalid_question",
            "Provide a clear research question with at least 3 alphanumeric characters.",
        )
    return (
        "research_failed",
        "Check network connectivity and Gemini API status, then retry.",
    )


class _ProgressTracker:
    """Tracks selected-agent progress and records human-readable execution events."""

    def __init__(self, callback: ProgressCallback | None = None) -> None:
        self._callback = callback
        self._events: list[str] = []
        self._total_selected = 1  # Team Manager is always selected first.
        self._completed_count = 0

    def configure_selected_count(self, selected_agents: list[AgentRole]) -> None:
        """Set total selected stages (Team Manager + dynamically selected specialists)."""
        self._total_selected = 1 + len(selected_agents)

    def _percent(self) -> int:
        if self._total_selected <= 0:
            return 0
        return min(100, round((self._completed_count / self._total_selected) * 100))

    def emit(self, stage: str, status: StageStatus, message: str, *, mark_completed: bool = False) -> None:
        """Record a progress event and notify an optional callback."""
        if mark_completed:
            self._completed_count = min(self._total_selected, self._completed_count + 1)
        pct = self._percent()
        self._events.append(f"[{pct}%] {stage}: {message}")
        if self._callback is not None:
            self._callback(stage, status.value, pct)

    def snapshot(self, stages: list[WorkflowStageStatus], current_stage: str) -> WorkflowProgress:
        """Build a WorkflowProgress summary from final stage records."""
        selected_stages = [s for s in stages if s.selected]
        completed = sum(1 for s in selected_stages if s.status is StageStatus.COMPLETED)
        failed = sum(1 for s in selected_stages if s.status is StageStatus.FAILED)
        skipped = sum(1 for s in selected_stages if s.status is StageStatus.SKIPPED)
        not_selected = sum(1 for s in stages if not s.selected)
        total = len(selected_stages)
        pct = min(100, round((completed / total) * 100)) if total else 0
        return WorkflowProgress(
            total_selected_agents=total,
            completed_agents=completed,
            failed_agents=failed,
            skipped_agents=skipped,
            not_selected_agents=not_selected,
            percent_complete=pct,
            current_stage=current_stage,
            events=list(self._events),
        )


class MultiAgentOrchestrator:
    """Coordinates dynamic multi-agent workflows with progress tracking and recovery."""

    def __init__(
        self,
        team_manager: TeamManagerAgent | None = None,
        research_agent: ResearchAgent | None = None,
        writer_agent: WriterAgent | None = None,
        reviewer_agent: ReviewerAgent | None = None,
    ) -> None:
        self.team_manager = team_manager if team_manager is not None else TeamManagerAgent()
        self.research_agent = research_agent if research_agent is not None else ResearchAgent()
        self.writer_agent = writer_agent if writer_agent is not None else WriterAgent()
        self.reviewer_agent = reviewer_agent if reviewer_agent is not None else ReviewerAgent()

    def _validate_options(
        self,
        *,
        workflow_type: WorkflowType | str | None,
        writing_style: WritingStyle | str | None,
        auto_revise: bool,
        max_revisions: int,
        min_quality_score: int,
        recover_on_error: bool,
    ) -> tuple[WorkflowType | None, WritingStyle | None]:
        """Validate workflow options before starting any agent."""
        if not isinstance(auto_revise, bool):
            raise ValueError("auto_revise must be a boolean.")
        if not isinstance(recover_on_error, bool):
            raise ValueError("recover_on_error must be a boolean.")
        if isinstance(max_revisions, bool) or not isinstance(max_revisions, int):
            raise ValueError("max_revisions must be an integer.")
        if max_revisions < 0 or max_revisions > MAX_REVISIONS_LIMIT:
            raise ValueError(
                f"max_revisions must be between 0 and {MAX_REVISIONS_LIMIT} to prevent infinite loops."
            )
        if isinstance(min_quality_score, bool) or not isinstance(min_quality_score, int):
            raise ValueError("min_quality_score must be an integer.")
        if min_quality_score < 0 or min_quality_score > 100:
            raise ValueError("min_quality_score must be between 0 and 100.")

        resolved_workflow = (
            self.team_manager.validate_workflow_type(workflow_type)
            if workflow_type is not None
            else None
        )
        resolved_style = (
            self.writer_agent.validate_style(writing_style)
            if writing_style is not None
            else None
        )
        return resolved_workflow, resolved_style

    def _build_stages(
        self,
        *,
        selected_agents: set[AgentRole] | None,
        workflow_type: WorkflowType,
        tm_status: StageStatus,
        tm_attempts: int = 0,
        tm_detail: str = "",
        res_status: StageStatus | None = None,
        res_attempts: int = 0,
        res_detail: str = "",
        wri_status: StageStatus | None = None,
        wri_attempts: int = 0,
        wri_detail: str = "",
        rev_status: StageStatus | None = None,
        rev_attempts: int = 0,
        rev_detail: str = "",
    ) -> list[WorkflowStageStatus]:
        """Build ordered status records distinguishing selected vs not_selected stages."""
        active = (
            selected_agents
            if selected_agents is not None
            else {AgentRole.RESEARCH, AgentRole.WRITER, AgentRole.REVIEWER}
        )

        def resolve_specialist(
            role: AgentRole,
            explicit_status: StageStatus | None,
            explicit_detail: str,
        ) -> tuple[bool, StageStatus, str]:
            if role not in active:
                return (
                    False,
                    StageStatus.NOT_SELECTED,
                    explicit_detail or f"Not needed for '{workflow_type.value}' workflow.",
                )
            return True, explicit_status if explicit_status is not None else StageStatus.SKIPPED, explicit_detail

        res_sel, res_st, res_msg = resolve_specialist(AgentRole.RESEARCH, res_status, res_detail)
        wri_sel, wri_st, wri_msg = resolve_specialist(AgentRole.WRITER, wri_status, wri_detail)
        rev_sel, rev_st, rev_msg = resolve_specialist(AgentRole.REVIEWER, rev_status, rev_detail)

        return [
            WorkflowStageStatus(
                stage="team_manager",
                agent_name="Team Manager Agent",
                status=tm_status,
                selected=True,
                attempts=tm_attempts,
                detail=tm_detail,
            ),
            WorkflowStageStatus(
                stage="research",
                agent_name="Research Agent",
                status=res_st,
                selected=res_sel,
                attempts=res_attempts,
                detail=res_msg,
            ),
            WorkflowStageStatus(
                stage="writer",
                agent_name="Writer Agent",
                status=wri_st,
                selected=wri_sel,
                attempts=wri_attempts,
                detail=wri_msg,
            ),
            WorkflowStageStatus(
                stage="reviewer",
                agent_name="Reviewer Agent",
                status=rev_st,
                selected=rev_sel,
                attempts=rev_attempts,
                detail=rev_msg,
            ),
        ]

    def run_workflow(
        self,
        question: str,
        *,
        workflow_type: WorkflowType | str | None = None,
        writing_style: WritingStyle | str | None = None,
        auto_revise: bool = True,
        max_revisions: int = DEFAULT_MAX_REVISIONS,
        min_quality_score: int = DEFAULT_MIN_QUALITY_SCORE,
        recover_on_error: bool = False,
        use_web_search: bool | None = None,
        progress_callback: ProgressCallback | None = None,
        stage_observer: StageObserver | None = None,
    ) -> WorkflowResult:
        """Execute a dynamic, intelligently routed multi-agent workflow."""
        safe_question = question.strip() if isinstance(question, str) else ""
        tracker = _ProgressTracker(callback=progress_callback)
        recovery_actions: list[str] = []

        try:
            requested_workflow, validated_style = self._validate_options(
                workflow_type=workflow_type,
                writing_style=writing_style,
                auto_revise=auto_revise,
                max_revisions=max_revisions,
                min_quality_score=min_quality_score,
                recover_on_error=recover_on_error,
            )
        except (InvalidWorkflowTypeError, InvalidWritingStyleError, ValueError) as exc:
            tracker.emit("configuration", StageStatus.FAILED, str(exc))
            stages = self._build_stages(
                selected_agents=None,
                workflow_type=WorkflowType.FULL_MULTI_AGENT,
                tm_status=StageStatus.SKIPPED,
                tm_detail="Skipped due to invalid workflow options.",
            )
            return WorkflowResult(
                question=safe_question,
                execution_status="failed",
                stages=stages,
                progress=tracker.snapshot(stages, "configuration"),
                recovery_hint="Check workflow_type, writing_style, max_revisions (0-3), and min_quality_score (0-100).",
                error=str(exc),
                error_stage="configuration",
                error_code="invalid_configuration",
            )

        # Stage 1: Team Manager Agent (classification + dynamic agent selection)
        tm_attempts = 1
        _notify_stage_observer(
            stage_observer,
            {
                "type": "stage",
                "stage": "team_manager",
                "agent_name": "Team Manager Agent",
                "status": "running",
                "selected": True,
                "attempts": tm_attempts,
                "detail": "Classifying request and selecting required specialist agents...",
                "percent_complete": tracker._percent(),
            },
        )
        try:
            team_plan = self.team_manager.create_plan(question, workflow_type=requested_workflow)
        except InvalidQuestionError as exc:
            _notify_stage_observer(
                stage_observer,
                {
                    "type": "stage",
                    "stage": "team_manager",
                    "agent_name": "Team Manager Agent",
                    "status": "failed",
                    "selected": True,
                    "attempts": tm_attempts,
                    "detail": str(exc),
                    "percent_complete": tracker._percent(),
                },
            )
            tracker.emit("team_manager", StageStatus.FAILED, str(exc))
            stages = self._build_stages(
                selected_agents=None,
                workflow_type=requested_workflow or WorkflowType.FULL_MULTI_AGENT,
                tm_status=StageStatus.FAILED,
                tm_attempts=tm_attempts,
                tm_detail=str(exc),
            )
            return WorkflowResult(
                question=safe_question,
                execution_status="failed",
                stages=stages,
                workflow_type=requested_workflow or WorkflowType.FULL_MULTI_AGENT,
                progress=tracker.snapshot(stages, "team_manager"),
                recovery_hint="Provide a non-empty question with at least 3 alphanumeric characters.",
                error=str(exc),
                error_stage="team_manager",
                error_code="invalid_question",
            )
        except Exception as exc:
            if recover_on_error and not isinstance(self.team_manager.planner, RuleBasedPlanner):
                try:
                    cleaned_q = self.team_manager.validate_question(question)
                    team_plan = RuleBasedPlanner().plan(cleaned_q, workflow_type=requested_workflow)
                    tm_attempts += 1
                    recovery_actions.append(
                        "Team Manager planner failed; recovered using built-in RuleBasedPlanner."
                    )
                except Exception:
                    team_plan = None
            else:
                team_plan = None

            if team_plan is None:
                err_msg = str(exc) or "Team Manager failed to create a workflow plan."
                _notify_stage_observer(
                    stage_observer,
                    {
                        "type": "stage",
                        "stage": "team_manager",
                        "agent_name": "Team Manager Agent",
                        "status": "failed",
                        "selected": True,
                        "attempts": tm_attempts,
                        "detail": err_msg,
                        "percent_complete": tracker._percent(),
                    },
                )
                tracker.emit("team_manager", StageStatus.FAILED, err_msg)
                stages = self._build_stages(
                    selected_agents=None,
                    workflow_type=requested_workflow or WorkflowType.FULL_MULTI_AGENT,
                    tm_status=StageStatus.FAILED,
                    tm_attempts=tm_attempts,
                    tm_detail=err_msg,
                )
                return WorkflowResult(
                    question=safe_question,
                    execution_status="failed",
                    stages=stages,
                    workflow_type=requested_workflow or WorkflowType.FULL_MULTI_AGENT,
                    progress=tracker.snapshot(stages, "team_manager"),
                    recovery_hint="Retry with default RuleBasedPlanner or enable recover_on_error=True.",
                    error=err_msg,
                    error_stage="team_manager",
                    error_code="planning_failed",
                )

        active_workflow_type = team_plan.workflow_type
        active_task_type = team_plan.task_type
        selected_agents = list(team_plan.selected_agents)
        selected_set = set(selected_agents)

        tracker.configure_selected_count(selected_agents)
        tm_detail = (
            f"Classified '{active_task_type.value}' -> '{active_workflow_type.value}' "
            f"(primary='{team_plan.primary_agent.value}', selected={[a.value for a in selected_agents]})."
        )
        tracker.emit("team_manager", StageStatus.COMPLETED, tm_detail, mark_completed=True)
        _notify_stage_observer(
            stage_observer,
            {
                "type": "stage",
                "stage": "team_manager",
                "agent_name": "Team Manager Agent",
                "status": "completed",
                "selected": True,
                "attempts": tm_attempts,
                "detail": tm_detail,
                "percent_complete": tracker._percent(),
            },
        )
        planned_stages = self._build_stages(
            selected_agents=selected_set,
            workflow_type=active_workflow_type,
            tm_status=StageStatus.COMPLETED,
            tm_attempts=tm_attempts,
            tm_detail=tm_detail,
            res_status=StageStatus.PENDING,
            res_detail=_get_step_task(team_plan, AgentRole.RESEARCH, "")
            if AgentRole.RESEARCH in selected_set
            else "",
            wri_status=StageStatus.PENDING,
            wri_detail=_get_step_task(team_plan, AgentRole.WRITER, "")
            if AgentRole.WRITER in selected_set
            else "",
            rev_status=StageStatus.PENDING,
            rev_detail=_get_step_task(team_plan, AgentRole.REVIEWER, "")
            if AgentRole.REVIEWER in selected_set
            else "",
        )
        _notify_stage_observer(
            stage_observer,
            {
                "type": "plan",
                "workflow_type": active_workflow_type.value,
                "task_type": active_task_type.value,
                "selected_agents": [a.value for a in selected_agents],
                "team_plan": _serialize_team_plan(team_plan),
                "stages": [_serialize_stage_status(stage) for stage in planned_stages],
                "percent_complete": tracker._percent(),
            },
        )

        # Stage 2: Research Agent
        research_report: ResearchReport | None = None
        res_detail = ""
        res_attempts = 0
        if AgentRole.RESEARCH in selected_set:
            res_attempts = 1
            research_task = _get_step_task(
                team_plan,
                AgentRole.RESEARCH,
                f"Research key concepts for: {team_plan.question}",
            )
            _notify_stage_observer(
                stage_observer,
                {
                    "type": "stage",
                    "stage": "research",
                    "agent_name": "Research Agent",
                    "status": "running",
                    "selected": True,
                    "attempts": res_attempts,
                    "detail": research_task,
                    "percent_complete": tracker._percent(),
                },
            )
            try:
                research_context = f"Task type: {active_task_type.value}. Task: {research_task}"
                if (
                    use_web_search is not None
                    and "use_web_search" in inspect.signature(self.research_agent.research).parameters
                ):
                    research_report = self.research_agent.research(
                        team_plan.question,
                        context=research_context,
                        use_web_search=use_web_search,
                    )
                else:
                    research_report = self.research_agent.research(
                        team_plan.question,
                        context=research_context,
                    )
            except Exception as exc:
                err_msg = str(exc) or "Research Agent failed to generate a report."
                err_code, recovery_hint = _classify_research_error(exc)
                _notify_stage_observer(
                    stage_observer,
                    {
                        "type": "stage",
                        "stage": "research",
                        "agent_name": "Research Agent",
                        "status": "failed",
                        "selected": True,
                        "attempts": res_attempts,
                        "detail": err_msg,
                        "percent_complete": tracker._percent(),
                    },
                )
                tracker.emit("research", StageStatus.FAILED, err_msg)
                stages = self._build_stages(
                    selected_agents=selected_set,
                    workflow_type=active_workflow_type,
                    tm_status=StageStatus.COMPLETED,
                    tm_attempts=tm_attempts,
                    tm_detail=tm_detail,
                    res_status=StageStatus.FAILED,
                    res_attempts=res_attempts,
                    res_detail=err_msg,
                )
                return WorkflowResult(
                    question=team_plan.question,
                    execution_status="failed",
                    stages=stages,
                    workflow_type=active_workflow_type,
                    task_type=active_task_type,
                    selected_agents=selected_agents,
                    progress=tracker.snapshot(stages, "research"),
                    team_plan=team_plan,
                    recovery_actions=recovery_actions,
                    recovery_hint=recovery_hint,
                    error=err_msg,
                    error_stage="research",
                    error_code=err_code,
                )

            source_summary = (
                f", sources={len(research_report.sources)}, web_search={research_report.web_search_used}"
                if research_report.web_search_used
                else ""
            )
            res_detail = (
                f"Generated structured report '{research_report.title}' "
                f"({len(research_report.sections)} sections, model={research_report.model}{source_summary})."
            )
            tracker.emit("research", StageStatus.COMPLETED, res_detail, mark_completed=True)
            _notify_stage_observer(
                stage_observer,
                {
                    "type": "stage",
                    "stage": "research",
                    "agent_name": "Research Agent",
                    "status": "completed",
                    "selected": True,
                    "attempts": res_attempts,
                    "detail": res_detail,
                    "percent_complete": tracker._percent(),
                },
            )

        # Short-circuit cleanly for Research-Only workflow (prevent unnecessary Writer/Reviewer calls)
        if AgentRole.WRITER not in selected_set:
            assert research_report is not None
            tracker.emit(
                "writer",
                StageStatus.NOT_SELECTED,
                f"Skipped Writer Agent (not selected for '{active_workflow_type.value}').",
            )
            tracker.emit(
                "reviewer",
                StageStatus.NOT_SELECTED,
                f"Skipped Reviewer Agent (not selected for '{active_workflow_type.value}').",
            )
            stages = self._build_stages(
                selected_agents=selected_set,
                workflow_type=active_workflow_type,
                tm_status=StageStatus.COMPLETED,
                tm_attempts=tm_attempts,
                tm_detail=tm_detail,
                res_status=StageStatus.COMPLETED,
                res_attempts=res_attempts,
                res_detail=res_detail,
            )
            final_output = WorkflowFinalOutput(
                title=research_report.title,
                markdown=research_report.to_markdown(),
                quality_score=None,
                factual_accuracy_verified=False,
                verification_disclaimer=DEFAULT_VERIFICATION_DISCLAIMER,
                ready_for_study=True,
            )
            return WorkflowResult(
                question=team_plan.question,
                execution_status="completed_with_recovery" if recovery_actions else "completed",
                stages=stages,
                workflow_type=active_workflow_type,
                task_type=active_task_type,
                selected_agents=selected_agents,
                progress=tracker.snapshot(stages, "final_output"),
                team_plan=team_plan,
                research_report=research_report,
                final_output=final_output,
                recovery_actions=recovery_actions,
            )

        # Stage 3: Writer Agent (receives structured ResearchReport directly)
        assert research_report is not None
        writer_task = _get_step_task(
            team_plan,
            AgentRole.WRITER,
            f"Organize study notes for: {team_plan.question}",
        )
        resolved_style = _resolve_writing_style(
            team_plan.question,
            writer_task,
            validated_style,
            self.writer_agent,
        )
        writer_attempts = 1
        study_notes: StudyNotes | None = None
        _notify_stage_observer(
            stage_observer,
            {
                "type": "stage",
                "stage": "writer",
                "agent_name": "Writer Agent",
                "status": "running",
                "selected": True,
                "attempts": writer_attempts,
                "detail": f"Generating {resolved_style.value} study notes: {writer_task}",
                "percent_complete": tracker._percent(),
            },
        )

        try:
            study_notes = self.writer_agent.write_notes(
                research_report,
                style=resolved_style,
                instructions=writer_task,
            )
        except Exception as exc:
            if recover_on_error and not isinstance(self.writer_agent.provider, LocalWriterProvider):
                try:
                    study_notes = LocalWriterProvider().generate_study_notes(
                        research_report,
                        style=resolved_style,
                        instructions=writer_task,
                    )
                    writer_attempts += 1
                    recovery_actions.append(
                        "Writer provider failed; recovered using built-in LocalWriterProvider."
                    )
                except Exception:
                    study_notes = None

            if study_notes is None:
                err_msg = str(exc) or "Writer Agent failed to create study notes."
                _notify_stage_observer(
                    stage_observer,
                    {
                        "type": "stage",
                        "stage": "writer",
                        "agent_name": "Writer Agent",
                        "status": "failed",
                        "selected": True,
                        "attempts": writer_attempts,
                        "detail": err_msg,
                        "percent_complete": tracker._percent(),
                    },
                )
                tracker.emit("writer", StageStatus.FAILED, err_msg)
                stages = self._build_stages(
                    selected_agents=selected_set,
                    workflow_type=active_workflow_type,
                    tm_status=StageStatus.COMPLETED,
                    tm_attempts=tm_attempts,
                    tm_detail=tm_detail,
                    res_status=StageStatus.COMPLETED,
                    res_attempts=res_attempts,
                    res_detail=res_detail,
                    wri_status=StageStatus.FAILED,
                    wri_attempts=writer_attempts,
                    wri_detail=err_msg,
                )
                return WorkflowResult(
                    question=team_plan.question,
                    execution_status="partial_failure",
                    stages=stages,
                    workflow_type=active_workflow_type,
                    task_type=active_task_type,
                    selected_agents=selected_agents,
                    progress=tracker.snapshot(stages, "writer"),
                    team_plan=team_plan,
                    research_report=research_report,
                    recovery_actions=recovery_actions,
                    recovery_hint=(
                        "Research succeeded. Retry writing or enable recover_on_error=True "
                        "to fall back to LocalWriterProvider."
                    ),
                    error=err_msg,
                    error_stage="writer",
                    error_code="writing_failed",
                )

        wri_initial_detail = (
            f"Generated {study_notes.style.value} study notes ({len(study_notes.sections)} sections)."
        )
        tracker.emit("writer", StageStatus.COMPLETED, wri_initial_detail, mark_completed=True)
        _notify_stage_observer(
            stage_observer,
            {
                "type": "stage",
                "stage": "writer",
                "agent_name": "Writer Agent",
                "status": "completed",
                "selected": True,
                "attempts": writer_attempts,
                "detail": wri_initial_detail,
                "percent_complete": tracker._percent(),
            },
        )

        # Short-circuit cleanly for Research + Writing workflow (prevent unnecessary Reviewer call)
        if AgentRole.REVIEWER not in selected_set:
            tracker.emit(
                "reviewer",
                StageStatus.NOT_SELECTED,
                f"Skipped Reviewer Agent (not selected for '{active_workflow_type.value}').",
            )
            stages = self._build_stages(
                selected_agents=selected_set,
                workflow_type=active_workflow_type,
                tm_status=StageStatus.COMPLETED,
                tm_attempts=tm_attempts,
                tm_detail=tm_detail,
                res_status=StageStatus.COMPLETED,
                res_attempts=res_attempts,
                res_detail=res_detail,
                wri_status=StageStatus.COMPLETED,
                wri_attempts=writer_attempts,
                wri_detail=wri_initial_detail,
            )
            final_output = WorkflowFinalOutput(
                title=study_notes.title,
                markdown=study_notes.to_markdown(),
                quality_score=None,
                factual_accuracy_verified=False,
                verification_disclaimer=DEFAULT_VERIFICATION_DISCLAIMER,
                ready_for_study=True,
            )
            return WorkflowResult(
                question=team_plan.question,
                execution_status="completed_with_recovery" if recovery_actions else "completed",
                stages=stages,
                workflow_type=active_workflow_type,
                task_type=active_task_type,
                selected_agents=selected_agents,
                progress=tracker.snapshot(stages, "final_output"),
                team_plan=team_plan,
                research_report=research_report,
                study_notes=study_notes,
                final_output=final_output,
                recovery_actions=recovery_actions,
            )

        # Stage 4: Reviewer Agent + Bounded Revision Loop (for full_multi_agent only)
        reviewer_task = _get_step_task(
            team_plan,
            AgentRole.REVIEWER,
            "Review study notes for clarity, completeness, relevance, repetition, and organization.",
        )
        reviewer_attempts = 1
        revisions_performed = 0
        revision_triggered = False
        review_report: ReviewReport | None = None
        _notify_stage_observer(
            stage_observer,
            {
                "type": "stage",
                "stage": "reviewer",
                "agent_name": "Reviewer Agent",
                "status": "running",
                "selected": True,
                "attempts": reviewer_attempts,
                "detail": reviewer_task,
                "percent_complete": tracker._percent(),
            },
        )

        try:
            review_report = self.reviewer_agent.review(study_notes, focus=reviewer_task)
        except Exception as exc:
            if recover_on_error and not isinstance(self.reviewer_agent.provider, LocalReviewerProvider):
                try:
                    review_report = LocalReviewerProvider().generate_review(
                        study_notes,
                        focus=reviewer_task,
                    )
                    reviewer_attempts += 1
                    recovery_actions.append(
                        "Reviewer provider failed; recovered using built-in LocalReviewerProvider."
                    )
                except Exception:
                    review_report = None

            if review_report is None:
                err_msg = str(exc) or "Reviewer Agent failed to review study notes."
                _notify_stage_observer(
                    stage_observer,
                    {
                        "type": "stage",
                        "stage": "reviewer",
                        "agent_name": "Reviewer Agent",
                        "status": "failed",
                        "selected": True,
                        "attempts": reviewer_attempts,
                        "detail": err_msg,
                        "percent_complete": tracker._percent(),
                    },
                )
                tracker.emit("reviewer", StageStatus.FAILED, err_msg)
                stages = self._build_stages(
                    selected_agents=selected_set,
                    workflow_type=active_workflow_type,
                    tm_status=StageStatus.COMPLETED,
                    tm_attempts=tm_attempts,
                    tm_detail=tm_detail,
                    res_status=StageStatus.COMPLETED,
                    res_attempts=res_attempts,
                    res_detail=res_detail,
                    wri_status=StageStatus.COMPLETED,
                    wri_attempts=writer_attempts,
                    wri_detail=wri_initial_detail,
                    rev_status=StageStatus.FAILED,
                    rev_attempts=reviewer_attempts,
                    rev_detail=err_msg,
                )
                return WorkflowResult(
                    question=team_plan.question,
                    execution_status="partial_failure",
                    stages=stages,
                    workflow_type=active_workflow_type,
                    task_type=active_task_type,
                    selected_agents=selected_agents,
                    progress=tracker.snapshot(stages, "reviewer"),
                    team_plan=team_plan,
                    research_report=research_report,
                    study_notes=study_notes,
                    final_output=WorkflowFinalOutput(
                        title=study_notes.title,
                        markdown=study_notes.to_markdown(),
                        quality_score=None,
                        factual_accuracy_verified=False,
                        verification_disclaimer=DEFAULT_VERIFICATION_DISCLAIMER,
                        ready_for_study=False,
                    ),
                    recovery_actions=recovery_actions,
                    recovery_hint=(
                        "Study notes were generated, but review failed. Enable recover_on_error=True "
                        "to fall back to LocalReviewerProvider."
                    ),
                    error=err_msg,
                    error_stage="reviewer",
                    error_code="review_failed",
                )

        allow_revisions = (
            auto_revise
            and max_revisions > 0
            and active_workflow_type is WorkflowType.FULL_MULTI_AGENT
        )

        if allow_revisions and _has_important_issues(review_report, min_quality_score):
            revision_triggered = True
            while revisions_performed < max_revisions and _has_important_issues(
                review_report, min_quality_score
            ):
                next_revision = revisions_performed + 1
                revision_instructions = _build_revision_instructions(
                    writer_task,
                    review_report,
                    next_revision,
                )
                tracker.emit(
                    "writer",
                    StageStatus.COMPLETED,
                    f"Starting revision {next_revision}/{max_revisions} based on review feedback.",
                )

                writer_attempts += 1
                _notify_stage_observer(
                    stage_observer,
                    {
                        "type": "stage",
                        "stage": "reviewer",
                        "agent_name": "Reviewer Agent",
                        "status": "completed",
                        "selected": True,
                        "attempts": reviewer_attempts,
                        "detail": (
                            f"Initial review scored {review_report.quality_score}/100; "
                            f"requesting revision {next_revision}/{max_revisions}."
                        ),
                        "percent_complete": tracker._percent(),
                    },
                )
                _notify_stage_observer(
                    stage_observer,
                    {
                        "type": "stage",
                        "stage": "writer",
                        "agent_name": "Writer Agent",
                        "status": "running",
                        "selected": True,
                        "attempts": writer_attempts,
                        "detail": (
                            f"Revising study notes (revision {next_revision}/{max_revisions}) "
                            "based on reviewer feedback..."
                        ),
                        "percent_complete": tracker._percent(),
                    },
                )
                try:
                    revised_notes = self.writer_agent.write_notes(
                        research_report,
                        style=resolved_style,
                        instructions=revision_instructions,
                    )
                except Exception as exc:
                    if recover_on_error:
                        recovery_note = (
                            f"Revision {next_revision} failed; preserved previous valid study notes."
                        )
                        recovery_actions.append(recovery_note)
                        tracker.emit("writer", StageStatus.COMPLETED, recovery_note)
                        _notify_stage_observer(
                            stage_observer,
                            {
                                "type": "stage",
                                "stage": "writer",
                                "agent_name": "Writer Agent",
                                "status": "completed",
                                "selected": True,
                                "attempts": writer_attempts,
                                "detail": recovery_note,
                                "percent_complete": tracker._percent(),
                            },
                        )
                        break
                    err_msg = str(exc) or "Writer Agent failed during revision."
                    _notify_stage_observer(
                        stage_observer,
                        {
                            "type": "stage",
                            "stage": "writer",
                            "agent_name": "Writer Agent",
                            "status": "failed",
                            "selected": True,
                            "attempts": writer_attempts,
                            "detail": err_msg,
                            "percent_complete": tracker._percent(),
                        },
                    )
                    tracker.emit("writer", StageStatus.FAILED, err_msg)
                    stages = self._build_stages(
                        selected_agents=selected_set,
                        workflow_type=active_workflow_type,
                        tm_status=StageStatus.COMPLETED,
                        tm_attempts=tm_attempts,
                        tm_detail=tm_detail,
                        res_status=StageStatus.COMPLETED,
                        res_attempts=res_attempts,
                        res_detail=res_detail,
                        wri_status=StageStatus.FAILED,
                        wri_attempts=writer_attempts,
                        wri_detail=err_msg,
                        rev_status=StageStatus.COMPLETED,
                        rev_attempts=reviewer_attempts,
                        rev_detail=(
                            f"Initial review scored {review_report.quality_score}/100; "
                            "revision could not complete."
                        ),
                    )
                    return WorkflowResult(
                        question=team_plan.question,
                        execution_status="partial_failure",
                        stages=stages,
                        workflow_type=active_workflow_type,
                        task_type=active_task_type,
                        selected_agents=selected_agents,
                        progress=tracker.snapshot(stages, "writer_revision"),
                        team_plan=team_plan,
                        research_report=research_report,
                        study_notes=study_notes,
                        review_report=review_report,
                        final_output=WorkflowFinalOutput(
                            title=study_notes.title,
                            markdown=study_notes.to_markdown(),
                            quality_score=review_report.quality_score,
                            factual_accuracy_verified=review_report.factual_accuracy_verified,
                            verification_disclaimer=review_report.verification_disclaimer,
                            ready_for_study=False,
                        ),
                        revisions_performed=revisions_performed,
                        revision_triggered=revision_triggered,
                        recovery_actions=recovery_actions,
                        recovery_hint="Set recover_on_error=True to preserve initial notes if a revision fails.",
                        error=err_msg,
                        error_stage="writer_revision",
                        error_code="revision_writing_failed",
                    )

                study_notes = revised_notes
                revisions_performed = next_revision

                reviewer_attempts += 1
                _notify_stage_observer(
                    stage_observer,
                    {
                        "type": "stage",
                        "stage": "writer",
                        "agent_name": "Writer Agent",
                        "status": "completed",
                        "selected": True,
                        "attempts": writer_attempts,
                        "detail": (
                            f"Completed revision {revisions_performed}/{max_revisions} "
                            f"({len(study_notes.sections)} sections)."
                        ),
                        "percent_complete": tracker._percent(),
                    },
                )
                _notify_stage_observer(
                    stage_observer,
                    {
                        "type": "stage",
                        "stage": "reviewer",
                        "agent_name": "Reviewer Agent",
                        "status": "running",
                        "selected": True,
                        "attempts": reviewer_attempts,
                        "detail": f"Re-reviewing revised study notes (attempt {reviewer_attempts})...",
                        "percent_complete": tracker._percent(),
                    },
                )
                try:
                    review_report = self.reviewer_agent.review(study_notes, focus=reviewer_task)
                except Exception as exc:
                    if recover_on_error:
                        review_report = LocalReviewerProvider().generate_review(
                            study_notes,
                            focus=reviewer_task,
                        )
                        recovery_actions.append(
                            f"Review during revision {next_revision} failed; recovered with LocalReviewerProvider."
                        )
                        break

                    err_msg = str(exc) or "Reviewer Agent failed while checking revised notes."
                    _notify_stage_observer(
                        stage_observer,
                        {
                            "type": "stage",
                            "stage": "reviewer",
                            "agent_name": "Reviewer Agent",
                            "status": "failed",
                            "selected": True,
                            "attempts": reviewer_attempts,
                            "detail": err_msg,
                            "percent_complete": tracker._percent(),
                        },
                    )
                    wri_detail = (
                        f"Generated {study_notes.style.value} study notes "
                        f"(revisions={revisions_performed})."
                    )
                    tracker.emit("reviewer", StageStatus.FAILED, err_msg)
                    stages = self._build_stages(
                        selected_agents=selected_set,
                        workflow_type=active_workflow_type,
                        tm_status=StageStatus.COMPLETED,
                        tm_attempts=tm_attempts,
                        tm_detail=tm_detail,
                        res_status=StageStatus.COMPLETED,
                        res_attempts=res_attempts,
                        res_detail=res_detail,
                        wri_status=StageStatus.COMPLETED,
                        wri_attempts=writer_attempts,
                        wri_detail=wri_detail,
                        rev_status=StageStatus.FAILED,
                        rev_attempts=reviewer_attempts,
                        rev_detail=err_msg,
                    )
                    return WorkflowResult(
                        question=team_plan.question,
                        execution_status="partial_failure",
                        stages=stages,
                        workflow_type=active_workflow_type,
                        task_type=active_task_type,
                        selected_agents=selected_agents,
                        progress=tracker.snapshot(stages, "reviewer_revision"),
                        team_plan=team_plan,
                        research_report=research_report,
                        study_notes=study_notes,
                        final_output=WorkflowFinalOutput(
                            title=study_notes.title,
                            markdown=study_notes.to_markdown(),
                            quality_score=None,
                            factual_accuracy_verified=False,
                            verification_disclaimer=DEFAULT_VERIFICATION_DISCLAIMER,
                            ready_for_study=False,
                        ),
                        revisions_performed=revisions_performed,
                        revision_triggered=revision_triggered,
                        recovery_actions=recovery_actions,
                        recovery_hint="Enable recover_on_error=True to fall back to LocalReviewerProvider.",
                        error=err_msg,
                        error_stage="reviewer_revision",
                        error_code="revision_review_failed",
                    )

        wri_detail = (
            f"Generated {study_notes.style.value} study notes ({len(study_notes.sections)} sections, "
            f"revisions={revisions_performed})."
        )
        rev_detail = (
            f"Scored {review_report.quality_score}/100 across 5 categories "
            f"(issues={len(review_report.issues)}, factual_accuracy_verified={review_report.factual_accuracy_verified})."
        )
        tracker.emit("reviewer", StageStatus.COMPLETED, rev_detail, mark_completed=True)
        _notify_stage_observer(
            stage_observer,
            {
                "type": "stage",
                "stage": "reviewer",
                "agent_name": "Reviewer Agent",
                "status": "completed",
                "selected": True,
                "attempts": reviewer_attempts,
                "detail": rev_detail,
                "percent_complete": tracker._percent(),
            },
        )

        stages = self._build_stages(
            selected_agents=selected_set,
            workflow_type=active_workflow_type,
            tm_status=StageStatus.COMPLETED,
            tm_attempts=tm_attempts,
            tm_detail=tm_detail,
            res_status=StageStatus.COMPLETED,
            res_attempts=res_attempts,
            res_detail=res_detail,
            wri_status=StageStatus.COMPLETED,
            wri_attempts=writer_attempts,
            wri_detail=wri_detail,
            rev_status=StageStatus.COMPLETED,
            rev_attempts=reviewer_attempts,
            rev_detail=rev_detail,
        )
        final_output = WorkflowFinalOutput(
            title=study_notes.title,
            markdown=study_notes.to_markdown(),
            quality_score=review_report.quality_score,
            factual_accuracy_verified=review_report.factual_accuracy_verified,
            verification_disclaimer=review_report.verification_disclaimer,
            ready_for_study=not any(
                issue.severity.strip().lower() == "high" for issue in review_report.issues
            ),
        )

        return WorkflowResult(
            question=team_plan.question,
            execution_status="completed_with_recovery" if recovery_actions else "completed",
            stages=stages,
            workflow_type=active_workflow_type,
            task_type=active_task_type,
            selected_agents=selected_agents,
            progress=tracker.snapshot(stages, "final_output"),
            team_plan=team_plan,
            research_report=research_report,
            study_notes=study_notes,
            review_report=review_report,
            final_output=final_output,
            revisions_performed=revisions_performed,
            revision_triggered=revision_triggered,
            recovery_actions=recovery_actions,
        )
