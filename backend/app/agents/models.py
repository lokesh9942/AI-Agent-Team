"""Data models, shared validation, and custom exceptions for AI Agent Team."""

from dataclasses import dataclass, field
from enum import Enum

MIN_QUESTION_LENGTH = 3
MAX_QUESTION_LENGTH = 2000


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


class InvalidWorkflowTypeError(TeamManagerError, ValueError):
    """Raised when an unsupported workflow_type is requested."""


class ResearchAgentError(Exception):
    """Base exception for errors raised by the Research Agent."""


class MissingAPIKeyError(ResearchAgentError):
    """Raised when GEMINI_API_KEY is not configured."""


class ModelUnavailableError(ResearchAgentError):
    """Raised when the configured Gemini model cannot be verified or accessed."""


class ResearchGenerationError(ResearchAgentError):
    """Raised when generating or parsing a structured research report fails."""


class GeminiRateLimitError(ResearchGenerationError):
    """Raised when Gemini API rate limits or daily quota are exceeded."""


class WebSearchError(ResearchAgentError):
    """Base exception for errors raised during web search retrieval."""


class MissingSearchAPIKeyError(WebSearchError):
    """Raised when web search is required but the search API key is not configured."""


class SearchTimeoutError(WebSearchError):
    """Raised when a web search request times out."""


class EmptySearchResultsError(WebSearchError):
    """Raised when web search returns no usable sources."""


class WritingStyle(str, Enum):
    """Supported output styles for the Writer Agent."""

    SUMMARY = "summary"
    DETAILED = "detailed"


class WriterAgentError(Exception):
    """Base exception for errors raised by the Writer Agent."""


class InvalidReportError(WriterAgentError):
    """Raised when the input ResearchReport or research context is missing or invalid."""


class InvalidWritingStyleError(WriterAgentError, ValueError):
    """Raised when an unsupported writing style is requested."""


class WritingGenerationError(WriterAgentError):
    """Raised when generating or formatting study notes fails unexpectedly."""


class ReviewCategory(str, Enum):
    """Dimensions evaluated by the Reviewer Agent."""

    CLARITY = "clarity"
    COMPLETENESS = "completeness"
    RELEVANCE = "relevance"
    REPETITION = "repetition"
    ORGANIZATION = "organization"


class ReviewerAgentError(Exception):
    """Base exception for errors raised by the Reviewer Agent."""


class InvalidReviewInputError(ReviewerAgentError):
    """Raised when the content supplied for review is missing or invalid."""


class ReviewGenerationError(ReviewerAgentError):
    """Raised when generating or validating a ReviewReport fails."""


class StageStatus(str, Enum):
    """Execution status of a single stage in the multi-agent workflow."""

    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    NOT_SELECTED = "not_selected"


class TaskType(str, Enum):
    """Classified user request type determined by TeamManagerAgent."""

    FACT_LOOKUP = "fact_lookup"
    STUDY_WRITING = "study_writing"
    GUIDED_STUDY = "guided_study"
    COMPREHENSIVE_STUDY = "comprehensive_study"


class WorkflowType(str, Enum):
    """Workflow execution modes supported by Team Manager and Orchestrator."""

    RESEARCH_ONLY = "research_only"
    RESEARCH_AND_WRITING = "research_and_writing"
    RESEARCH_WRITING_REVIEW = "research_writing_review"
    FULL_MULTI_AGENT = "full_multi_agent"


def validate_question_text(question: str, max_length: int = MAX_QUESTION_LENGTH) -> str:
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

    if len(normalized) > max_length:
        raise InvalidQuestionError(
            f"Question is too long. Please keep it under {max_length} characters."
        )

    return normalized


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
    task_type: TaskType = TaskType.COMPREHENSIVE_STUDY
    workflow_type: WorkflowType = WorkflowType.FULL_MULTI_AGENT
    selected_agents: list[AgentRole] = field(
        default_factory=lambda: [AgentRole.RESEARCH, AgentRole.WRITER, AgentRole.REVIEWER]
    )


@dataclass(frozen=True)
class ResearchSection:
    """One themed section inside a structured research report."""

    heading: str
    key_points: list[str]


@dataclass(frozen=True)
class ResearchSource:
    """One validated web search source returned by a search provider."""

    title: str
    url: str
    description: str = ""
    provider: str = "tavily"


@dataclass(frozen=True)
class ResearchReport:
    """Structured research report generated by the Research Agent."""

    question: str
    title: str
    request_summary: str
    sections: list[ResearchSection]
    conclusion: str
    mode: str = "gemini"
    model: str = "gemini-4-hydrogen"
    sources: list[ResearchSource] = field(default_factory=list)
    knowledge_basis: str = "gemini_general_knowledge"
    web_search_used: bool = False
    sources_opened_verified: bool = False
    source_verification_note: str = ""

    def to_markdown(self) -> str:
        """Render the structured report as clean Markdown for downstream agents."""
        lines: list[str] = [
            f"# {self.title}",
            "",
            f"**Request Understanding:** {self.request_summary}",
            "",
        ]
        for section in self.sections:
            lines.append(f"## {section.heading}")
            for point in section.key_points:
                lines.append(f"- {point}")
            lines.append("")
        lines.extend(["## Conclusion", self.conclusion])
        if self.sources:
            lines.extend(["", "## Sources"])
            if not self.sources_opened_verified:
                lines.append(
                    "_Note: Source URLs and descriptions come from search snippets; "
                    "pages were not opened or independently fact-checked._"
                )
            for source in self.sources:
                snippet = f" — {source.description}" if source.description else ""
                lines.append(f"- [{source.title}]({source.url}){snippet}")
        return "\n".join(lines)


@dataclass(frozen=True)
class StudySection:
    """One organized section inside study notes produced by the Writer Agent."""

    heading: str
    summary: str
    key_points: list[str]
    detailed_explanation: str = ""


@dataclass(frozen=True)
class StudyNotes:
    """Structured study notes generated from a ResearchReport."""

    question: str
    title: str
    style: WritingStyle
    overview: str
    sections: list[StudySection]
    takeaways: list[str]
    conclusion: str
    markdown: str
    mode: str = "local_structured"

    def to_markdown(self) -> str:
        """Return the formatted Markdown study notes."""
        return self.markdown


DEFAULT_VERIFICATION_DISCLAIMER = (
    "Factual accuracy has not been verified against external reliable sources; "
    "this review evaluates clarity, completeness, relevance, repetition, and organization only."
)


@dataclass(frozen=True)
class ReviewIssue:
    """One specific weakness or defect identified during review."""

    category: ReviewCategory
    severity: str
    message: str
    location: str = ""


@dataclass(frozen=True)
class ReviewSuggestion:
    """One actionable improvement recommended by the Reviewer Agent."""

    category: ReviewCategory
    action: str
    priority: str = "medium"


@dataclass(frozen=True)
class ReviewReport:
    """Structured quality assessment produced by the Reviewer Agent."""

    target_type: str
    title: str
    question: str
    quality_score: int
    category_scores: dict[ReviewCategory, int]
    strengths: list[str]
    weaknesses: list[str]
    issues: list[ReviewIssue]
    suggestions: list[ReviewSuggestion]
    factual_accuracy_verified: bool = False
    verification_disclaimer: str = DEFAULT_VERIFICATION_DISCLAIMER
    mode: str = "local_deterministic"

    def to_markdown(self) -> str:
        """Render the review report as clean, readable Markdown."""
        lines: list[str] = [
            f"# Review Report: {self.title}",
            "",
            f"> **Reviewed Target:** {self.target_type} | **Quality Score:** {self.quality_score}/100",
            f"> **Verification Notice:** {self.verification_disclaimer}",
            "",
            "## Category Scores",
        ]
        for category in ReviewCategory:
            score = self.category_scores.get(category, 0)
            lines.append(f"- **{category.value.title()}:** {score}/20")

        lines.extend(["", "## Strengths"])
        if self.strengths:
            lines.extend(f"- {item}" for item in self.strengths)
        else:
            lines.append("- No notable strengths identified.")

        lines.extend(["", "## Weaknesses"])
        if self.weaknesses:
            lines.extend(f"- {item}" for item in self.weaknesses)
        else:
            lines.append("- No major structural weaknesses identified.")

        lines.extend(["", "## Issues"])
        if self.issues:
            for issue in self.issues:
                loc = f" ({issue.location})" if issue.location else ""
                lines.append(
                    f"- **[{issue.severity.upper()}] {issue.category.value.title()}{loc}:** {issue.message}"
                )
        else:
            lines.append("- No issues flagged.")

        lines.extend(["", "## Improvement Suggestions"])
        if self.suggestions:
            for suggestion in self.suggestions:
                lines.append(
                    f"- **[{suggestion.priority.upper()}] {suggestion.category.value.title()}:** {suggestion.action}"
                )
        else:
            lines.append("- No further structural improvements needed.")

        return "\n".join(lines)


@dataclass(frozen=True)
class WorkflowStageStatus:
    """Tracks the outcome of one agent stage in the orchestrator pipeline."""

    stage: str
    agent_name: str
    status: StageStatus
    selected: bool = True
    attempts: int = 0
    detail: str = ""


@dataclass(frozen=True)
class WorkflowProgress:
    """Live/summary progress snapshot across selected stages in a workflow run."""

    total_selected_agents: int
    completed_agents: int
    failed_agents: int
    skipped_agents: int
    not_selected_agents: int
    percent_complete: int
    current_stage: str
    events: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class WorkflowFinalOutput:
    """Final study package produced at the end of a workflow run."""

    title: str
    markdown: str
    quality_score: int | None
    factual_accuracy_verified: bool = False
    verification_disclaimer: str = DEFAULT_VERIFICATION_DISCLAIMER
    ready_for_study: bool = False


@dataclass(frozen=True)
class WorkflowResult:
    """Complete structured output and per-stage status returned by MultiAgentOrchestrator."""

    question: str
    execution_status: str
    stages: list[WorkflowStageStatus]
    workflow_type: WorkflowType = WorkflowType.FULL_MULTI_AGENT
    task_type: TaskType = TaskType.COMPREHENSIVE_STUDY
    selected_agents: list[AgentRole] = field(default_factory=list)
    progress: WorkflowProgress | None = None
    team_plan: TeamPlan | None = None
    research_report: ResearchReport | None = None
    study_notes: StudyNotes | None = None
    review_report: ReviewReport | None = None
    final_output: WorkflowFinalOutput | None = None
    revisions_performed: int = 0
    revision_triggered: bool = False
    recovery_actions: list[str] = field(default_factory=list)
    recovery_hint: str | None = None
    error: str | None = None
    error_stage: str | None = None
    error_code: str | None = None
