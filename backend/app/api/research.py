"""API route for generating structured research reports using the Research Agent."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.agents import (
    InvalidQuestionError,
    MissingAPIKeyError,
    ModelUnavailableError,
    ResearchAgent,
    ResearchGenerationError,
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


class ResearchSectionResponse(BaseModel):
    """One themed section inside a structured research report."""

    heading: str
    key_points: list[str]


class ResearchResponse(BaseModel):
    """Structured research report returned by POST /research."""

    question: str
    title: str
    request_summary: str
    sections: list[ResearchSectionResponse]
    conclusion: str
    mode: str
    model: str


@router.post(
    "/research",
    response_model=ResearchResponse,
    summary="Generate a structured research report with the Research Agent",
    responses={
        400: {"description": "Question or context is invalid."},
        502: {"description": "Gemini API request or response parsing failed."},
        503: {"description": "GEMINI_API_KEY is missing or the configured model is unavailable."},
    },
)
def run_research(
    payload: ResearchRequest,
    agent: ResearchAgent = Depends(get_research_agent),
) -> ResearchResponse:
    """Run the Research Agent on a question and return a structured report."""
    try:
        report = agent.research(payload.question, context=payload.context)
    except InvalidQuestionError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except (MissingAPIKeyError, ModelUnavailableError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ResearchGenerationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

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
    )
