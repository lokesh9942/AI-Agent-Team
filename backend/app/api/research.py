"""API route for generating structured research reports using the Research Agent."""

import inspect

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.agents import (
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



def build_research_response(report: ResearchReport) -> ResearchResponse:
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
    )


@router.post(
    "/research",
    response_model=ResearchResponse,
    summary="Generate a structured research report with the Research Agent",
    responses={
        400: {"description": "Question, context, or search parameter is invalid."},
        502: {"description": "Web search API or Gemini report generation failed."},
        503: {"description": "Required API credentials are missing or the configured Gemini model is unavailable."},
        504: {"description": "Web search request timed out."},
    },
)
def run_research(
    payload: ResearchRequest,
    agent: ResearchAgent = Depends(get_research_agent),
) -> ResearchResponse:
    """Run the Research Agent on a question and return a structured report."""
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
    except (ResearchGenerationError, WebSearchError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return build_research_response(report)
