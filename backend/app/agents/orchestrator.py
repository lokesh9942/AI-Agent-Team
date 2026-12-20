"""Central Multi-Agent Orchestrator coordinating Team Manager, Research, Writer, and Reviewer."""

import re

from app.agents.models import (
    DEFAULT_VERIFICATION_DISCLAIMER,
    AgentRole,
    InvalidQuestionError,
    InvalidWritingStyleError,
    MissingAPIKeyError,
    ModelUnavailableError,
    ResearchReport,
    ReviewReport,
    StageStatus,
    StudyNotes,
    TeamPlan,
    WorkflowFinalOutput,
    WorkflowResult,
    WorkflowStageStatus,
    WritingStyle,
)
from app.agents.research_agent import ResearchAgent
from app.agents.reviewer_agent import ReviewerAgent
from app.agents.team_manager import TeamManagerAgent
from app.agents.writer_agent import MAX_INSTRUCTIONS_LENGTH, WriterAgent

DEFAULT_MAX_REVISIONS = 1
MAX_REVISIONS_LIMIT = 3
DEFAULT_MIN_QUALITY_SCORE = 80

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


def _classify_research_error(exc: Exception) -> str:
    """Map ResearchAgent exceptions into stable internal error codes."""
    if isinstance(exc, MissingAPIKeyError):
        return "missing_api_key"
    if isinstance(exc, ModelUnavailableError):
        return "model_unavailable"
    if isinstance(exc, InvalidQuestionError):
        return "invalid_question"
    return "research_failed"


class MultiAgentOrchestrator:
    """Coordinates User Question -> Team Manager -> Research -> Writer -> Reviewer -> Final Output."""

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
        writing_style: WritingStyle | str | None,
        auto_revise: bool,
        max_revisions: int,
        min_quality_score: int,
    ) -> WritingStyle | None:
        """Validate workflow options before starting any agent."""
        if not isinstance(auto_revise, bool):
            raise ValueError("auto_revise must be a boolean.")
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
        if writing_style is not None:
            return self.writer_agent.validate_style(writing_style)
        return None

    def _build_stages(
        self,
        *,
        tm_status: StageStatus,
        tm_attempts: int = 0,
        tm_detail: str = "",
        res_status: StageStatus = StageStatus.SKIPPED,
        res_attempts: int = 0,
        res_detail: str = "",
        wri_status: StageStatus = StageStatus.SKIPPED,
        wri_attempts: int = 0,
        wri_detail: str = "",
        rev_status: StageStatus = StageStatus.SKIPPED,
        rev_attempts: int = 0,
        rev_detail: str = "",
    ) -> list[WorkflowStageStatus]:
        """Create ordered stage status records for all four agents."""
        return [
            WorkflowStageStatus(
                stage="team_manager",
                agent_name="Team Manager Agent",
                status=tm_status,
                attempts=tm_attempts,
                detail=tm_detail,
            ),
            WorkflowStageStatus(
                stage="research",
                agent_name="Research Agent",
                status=res_status,
                attempts=res_attempts,
                detail=res_detail,
            ),
            WorkflowStageStatus(
                stage="writer",
                agent_name="Writer Agent",
                status=wri_status,
                attempts=wri_attempts,
                detail=wri_detail,
            ),
            WorkflowStageStatus(
                stage="reviewer",
                agent_name="Reviewer Agent",
                status=rev_status,
                attempts=rev_attempts,
                detail=rev_detail,
            ),
        ]

    def run_workflow(
        self,
        question: str,
        *,
        writing_style: WritingStyle | str | None = None,
        auto_revise: bool = True,
        max_revisions: int = DEFAULT_MAX_REVISIONS,
        min_quality_score: int = DEFAULT_MIN_QUALITY_SCORE,
    ) -> WorkflowResult:
        """Execute the full multi-agent pipeline with per-stage error handling and bounded revisions."""
        safe_question = question.strip() if isinstance(question, str) else ""
        try:
            validated_style = self._validate_options(
                writing_style=writing_style,
                auto_revise=auto_revise,
                max_revisions=max_revisions,
                min_quality_score=min_quality_score,
            )
        except (InvalidWritingStyleError, ValueError) as exc:
            return WorkflowResult(
                question=safe_question,
                execution_status="failed",
                stages=self._build_stages(
                    tm_status=StageStatus.SKIPPED,
                    tm_detail="Skipped due to invalid workflow options.",
                ),
                error=str(exc),
                error_stage="configuration",
                error_code="invalid_configuration",
            )

        # Stage 1: Team Manager Agent
        try:
            team_plan = self.team_manager.create_plan(question)
        except InvalidQuestionError as exc:
            return WorkflowResult(
                question=safe_question,
                execution_status="failed",
                stages=self._build_stages(
                    tm_status=StageStatus.FAILED,
                    tm_attempts=1,
                    tm_detail=str(exc),
                ),
                error=str(exc),
                error_stage="team_manager",
                error_code="invalid_question",
            )
        except Exception as exc:
            err_msg = str(exc) or "Team Manager failed to create a workflow plan."
            return WorkflowResult(
                question=safe_question,
                execution_status="failed",
                stages=self._build_stages(
                    tm_status=StageStatus.FAILED,
                    tm_attempts=1,
                    tm_detail=err_msg,
                ),
                error=err_msg,
                error_stage="team_manager",
                error_code="planning_failed",
            )

        tm_detail = f"Identified primary specialist '{team_plan.primary_agent.value}' ({team_plan.intent})."

        # Stage 2: Research Agent
        research_task = _get_step_task(
            team_plan,
            AgentRole.RESEARCH,
            f"Research key concepts for: {team_plan.question}",
        )
        try:
            research_report = self.research_agent.research(
                team_plan.question,
                context=f"Team intent: {team_plan.intent}. Task: {research_task}",
            )
        except Exception as exc:
            err_msg = str(exc) or "Research Agent failed to generate a report."
            return WorkflowResult(
                question=team_plan.question,
                execution_status="failed",
                stages=self._build_stages(
                    tm_status=StageStatus.COMPLETED,
                    tm_attempts=1,
                    tm_detail=tm_detail,
                    res_status=StageStatus.FAILED,
                    res_attempts=1,
                    res_detail=err_msg,
                ),
                team_plan=team_plan,
                error=err_msg,
                error_stage="research",
                error_code=_classify_research_error(exc),
            )

        res_detail = (
            f"Generated structured report '{research_report.title}' "
            f"({len(research_report.sections)} sections, model={research_report.model})."
        )

        # Stage 3: Writer Agent (accepts structured ResearchReport directly)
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
        try:
            study_notes = self.writer_agent.write_notes(
                research_report,
                style=resolved_style,
                instructions=writer_task,
            )
        except Exception as exc:
            err_msg = str(exc) or "Writer Agent failed to create study notes."
            return WorkflowResult(
                question=team_plan.question,
                execution_status="partial_failure",
                stages=self._build_stages(
                    tm_status=StageStatus.COMPLETED,
                    tm_attempts=1,
                    tm_detail=tm_detail,
                    res_status=StageStatus.COMPLETED,
                    res_attempts=1,
                    res_detail=res_detail,
                    wri_status=StageStatus.FAILED,
                    wri_attempts=writer_attempts,
                    wri_detail=err_msg,
                ),
                team_plan=team_plan,
                research_report=research_report,
                error=err_msg,
                error_stage="writer",
                error_code="writing_failed",
            )

        # Stage 4: Reviewer Agent + Bounded Revision Loop
        reviewer_task = _get_step_task(
            team_plan,
            AgentRole.REVIEWER,
            "Review study notes for clarity, completeness, relevance, repetition, and organization.",
        )
        reviewer_attempts = 1
        revisions_performed = 0
        revision_triggered = False

        try:
            review_report = self.reviewer_agent.review(study_notes, focus=reviewer_task)
        except Exception as exc:
            err_msg = str(exc) or "Reviewer Agent failed to review study notes."
            wri_detail = f"Generated {study_notes.style.value} study notes ({len(study_notes.sections)} sections)."
            return WorkflowResult(
                question=team_plan.question,
                execution_status="partial_failure",
                stages=self._build_stages(
                    tm_status=StageStatus.COMPLETED,
                    tm_attempts=1,
                    tm_detail=tm_detail,
                    res_status=StageStatus.COMPLETED,
                    res_attempts=1,
                    res_detail=res_detail,
                    wri_status=StageStatus.COMPLETED,
                    wri_attempts=writer_attempts,
                    wri_detail=wri_detail,
                    rev_status=StageStatus.FAILED,
                    rev_attempts=reviewer_attempts,
                    rev_detail=err_msg,
                ),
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
                error=err_msg,
                error_stage="reviewer",
                error_code="review_failed",
            )

        if auto_revise and max_revisions > 0 and _has_important_issues(review_report, min_quality_score):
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

                writer_attempts += 1
                try:
                    revised_notes = self.writer_agent.write_notes(
                        research_report,
                        style=resolved_style,
                        instructions=revision_instructions,
                    )
                except Exception as exc:
                    err_msg = str(exc) or "Writer Agent failed during revision."
                    return WorkflowResult(
                        question=team_plan.question,
                        execution_status="partial_failure",
                        stages=self._build_stages(
                            tm_status=StageStatus.COMPLETED,
                            tm_attempts=1,
                            tm_detail=tm_detail,
                            res_status=StageStatus.COMPLETED,
                            res_attempts=1,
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
                        ),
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
                        error=err_msg,
                        error_stage="writer_revision",
                        error_code="revision_writing_failed",
                    )

                study_notes = revised_notes
                revisions_performed = next_revision

                reviewer_attempts += 1
                try:
                    review_report = self.reviewer_agent.review(study_notes, focus=reviewer_task)
                except Exception as exc:
                    err_msg = str(exc) or "Reviewer Agent failed while checking revised notes."
                    wri_detail = (
                        f"Generated {study_notes.style.value} study notes "
                        f"(revisions={revisions_performed})."
                    )
                    return WorkflowResult(
                        question=team_plan.question,
                        execution_status="partial_failure",
                        stages=self._build_stages(
                            tm_status=StageStatus.COMPLETED,
                            tm_attempts=1,
                            tm_detail=tm_detail,
                            res_status=StageStatus.COMPLETED,
                            res_attempts=1,
                            res_detail=res_detail,
                            wri_status=StageStatus.COMPLETED,
                            wri_attempts=writer_attempts,
                            wri_detail=wri_detail,
                            rev_status=StageStatus.FAILED,
                            rev_attempts=reviewer_attempts,
                            rev_detail=err_msg,
                        ),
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
            execution_status="completed",
            stages=self._build_stages(
                tm_status=StageStatus.COMPLETED,
                tm_attempts=1,
                tm_detail=tm_detail,
                res_status=StageStatus.COMPLETED,
                res_attempts=1,
                res_detail=res_detail,
                wri_status=StageStatus.COMPLETED,
                wri_attempts=writer_attempts,
                wri_detail=wri_detail,
                rev_status=StageStatus.COMPLETED,
                rev_attempts=reviewer_attempts,
                rev_detail=rev_detail,
            ),
            team_plan=team_plan,
            research_report=research_report,
            study_notes=study_notes,
            review_report=review_report,
            final_output=final_output,
            revisions_performed=revisions_performed,
            revision_triggered=revision_triggered,
        )
