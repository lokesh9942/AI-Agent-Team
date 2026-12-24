"""API route for generating structured research reports using the Research Agent."""

import inspect

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from app.agents import (
    GeminiRateLimitError,
    InvalidQuestionError,
    MissingAPIKeyError,
    MissingSearchAPIKeyError,
    ModelUnavailableError,
    ResearchAgent,
    ResearchGenerationError,
    ResearchReport,
    SearchTimeoutError,
    WebSearchError,
)
from app.api.dependencies import (
    enforce_ai_rate_limit,
    get_current_user,
    get_history_repository,
    map_db_exception,
    resolve_optional_repository,
)
from app.core import AuthenticatedUser, RateLimitDecision
from app.db import HistoryRepository

router = APIRouter(tags=["Research"])


def get_research_agent() -> ResearchAgent:
    """Provide a ResearchAgent configured from current environment settings."""
    return ResearchAgent()


class ResearchRequest(BaseModel):
    """Request body accepted by POST /research."""

    question: str = Field(
        ...,
        description="The research question you want the Research Agent to investigate.",
        examples=["How does photosynthesis convert sunlight into chemical energy?"],
    )
    context: str = Field(
        default="",
        description="Optional background context (for example, from a Team Manager workflow step).",
        examples=[""],
    )

    @field_validator("context", mode="before")
    @classmethod
    def _coerce_null_context(cls, value: object) -> object:
        """Accept JSON null for optional context as an empty string."""
        return "" if value is None else value
    use_web_search: bool | None = Field(
        default=None,
        description=(
            "Optional toggle for live web search. Omit (null) to run web search automatically when "
            "TAVILY_API_KEY is configured, set true to require web search, or false to skip it."
        ),
        examples=[None],
    )
    max_search_results: int | None = Field(
        default=None,
        ge=1,
        le=10,
        description="Optional override (1-10) for the number of web search results to retrieve.",
        examples=[5],
    )
    save_to_history: bool = Field(
        default=True,
        description="Automatically persist the generated research report to history.",
    )
    conversation_id: str | None = Field(
        default=None,
        description="Optional existing conversation UUID to record this question and report.",
        examples=[None],
    )


class ResearchSectionResponse(BaseModel):
    """One themed section inside a structured research report."""

    heading: str
    key_points: list[str]


class ResearchSourceResponse(BaseModel):
    """One validated web search source returned by the search provider."""

    title: str
    url: str
    description: str = ""
    provider: str = "tavily"


class ResearchResponse(BaseModel):
    """Structured research report returned by POST /research."""

    question: str
    title: str
    request_summary: str
    sections: list[ResearchSectionResponse]
    conclusion: str
    mode: str
    model: str
    sources: list[ResearchSourceResponse] = Field(default_factory=list)
    knowledge_basis: str = "gemini_general_knowledge"
    web_search_used: bool = False
    sources_opened_verified: bool = False
    source_verification_note: str = ""
    research_id: str | None = None
    saved_to_history: bool = False
    conversation_id: str | None = None


def build_research_response(
    report: ResearchReport,
    *,
    research_id: str | None = None,
    saved_to_history: bool = False,
    conversation_id: str | None = None,
) -> ResearchResponse:
    """Convert an internal ResearchReport dataclass into a ResearchResponse model."""
    return ResearchResponse(
        question=report.question,
        title=report.title,
        request_summary=report.request_summary,
        sections=[
            ResearchSectionResponse(
                heading=section.heading,
                key_points=section.key_points,
            )
            for section in report.sections
        ],
        conclusion=report.conclusion,
        mode=report.mode,
        model=report.model,
        sources=[
            ResearchSourceResponse(
                title=source.title,
                url=source.url,
                description=source.description,
                provider=source.provider,
            )
            for source in report.sources
        ],
        knowledge_basis=report.knowledge_basis,
        web_search_used=report.web_search_used,
        sources_opened_verified=report.sources_opened_verified,
        source_verification_note=report.source_verification_note,
        research_id=research_id,
        saved_to_history=saved_to_history,
        conversation_id=conversation_id,
    )


@router.post(
    "/research",
    response_model=ResearchResponse,
    summary="Generate a structured research report with the Research Agent",
    responses={
        400: {"description": "Question, context, conversation_id, or search parameter is invalid."},
        401: {"description": "Missing or invalid authentication token."},
        404: {"description": "Specified conversation_id was not found."},
        429: {"description": "Gemini quota or application rate limit exceeded."},
        500: {"description": "Saving the generated report or messages to the database failed."},
        502: {"description": "Web search API or Gemini report generation failed."},
        503: {"description": "Required credentials, rate limiter, or Gemini model unavailable."},
        504: {"description": "Web search request timed out."},
    },
)
def run_research(
    payload: ResearchRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    _rate_limit: RateLimitDecision = Depends(enforce_ai_rate_limit),
    agent: ResearchAgent = Depends(get_research_agent),
    repo: HistoryRepository | None = Depends(get_history_repository),
) -> ResearchResponse:
    """Run the Research Agent on a question, optionally save to DB, and return a structured report."""
    del _rate_limit
    active_repo = resolve_optional_repository(repo)
    if active_repo is not None and payload.conversation_id is not None:
        try:
            active_repo.get_conversation(  # type: ignore[union-attr]
                payload.conversation_id,
                owner_user_id=current_user.user_id,
            )
        except Exception as exc:
            map_db_exception(exc)

    try:
        research_params = inspect.signature(agent.research).parameters
        if "use_web_search" in research_params and (
            payload.use_web_search is not None or payload.max_search_results is not None
        ):
            report = agent.research(
                payload.question,
                context=payload.context,
                use_web_search=payload.use_web_search,
                max_search_results=payload.max_search_results,
            )
        else:
            report = agent.research(payload.question, context=payload.context)
    except InvalidQuestionError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except (MissingAPIKeyError, MissingSearchAPIKeyError, ModelUnavailableError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except SearchTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except GeminiRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc
    except (ResearchGenerationError, WebSearchError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    saved_id: str | None = None
    saved_conv_id: str | None = None
    if active_repo is not None and (payload.save_to_history or payload.conversation_id is not None):
        try:
            saved_id, _created, saved_conv_id = active_repo.persist_interaction(  # type: ignore[union-attr]
                owner_user_id=current_user.user_id,
                report=report,
                save_report=payload.save_to_history,
                conversation_id=payload.conversation_id,
                user_question=report.question,
                assistant_content=report.to_markdown(),
            )
        except Exception as exc:
            map_db_exception(exc)

    return build_research_response(
        report,
        research_id=saved_id,
        saved_to_history=bool(saved_id),
        conversation_id=saved_conv_id,
    )
