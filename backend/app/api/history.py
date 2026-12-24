"""API routes for persistent research history (POST/GET/DELETE /history)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, Field

from app.agents.models import (
    MAX_QUESTION_LENGTH,
    ResearchReport,
    ResearchSection,
    ResearchSource,
)
from app.api.dependencies import get_current_user, get_history_repository, map_db_exception
from app.api.research import ResearchSectionResponse, ResearchSourceResponse
from app.core import AuthenticatedUser
from app.db import (
    MAX_RESEARCH_TITLE_LENGTH,
    HistoryRepository,
    ResearchHistoryORM,
    ensure_utc,
    orm_to_research_report,
)

MAX_SUMMARY_LENGTH = 4000
MAX_SECTION_HEADING_LENGTH = 300
MAX_KEY_POINT_LENGTH = 1500
MAX_SECTIONS_COUNT = 20
MAX_KEY_POINTS_PER_SECTION = 20
MAX_SOURCES_COUNT = 20
MAX_SOURCE_URL_LENGTH = 2048
MAX_SOURCE_DESCRIPTION_LENGTH = 2000
MAX_VERIFICATION_NOTE_LENGTH = 1000

router = APIRouter(tags=["History"])


class SaveResearchSectionRequest(BaseModel):
    """Bounded section input accepted by POST /history."""

    heading: str = Field(..., max_length=MAX_SECTION_HEADING_LENGTH)
    key_points: list[Annotated[str, Field(max_length=MAX_KEY_POINT_LENGTH)]] = Field(
        ...,
        min_length=1,
        max_length=MAX_KEY_POINTS_PER_SECTION,
    )


class SaveResearchSourceRequest(BaseModel):
    """Bounded source reference input accepted by POST /history."""

    title: str = Field(..., max_length=MAX_RESEARCH_TITLE_LENGTH)
    url: str = Field(..., max_length=MAX_SOURCE_URL_LENGTH)
    description: str = Field(default="", max_length=MAX_SOURCE_DESCRIPTION_LENGTH)
    provider: str = Field(default="tavily", max_length=100)


class SaveResearchHistoryRequest(BaseModel):
    """Payload accepted by POST /history, matching ResearchReport fields with bounds."""

    question: str = Field(
        ...,
        max_length=MAX_QUESTION_LENGTH,
        description="Original user research question.",
    )
    title: str = Field(
        ...,
        max_length=MAX_RESEARCH_TITLE_LENGTH,
        description="Generated report title.",
    )
    request_summary: str = Field(
        ...,
        max_length=MAX_SUMMARY_LENGTH,
        description="Summary of the user's request.",
    )
    sections: list[SaveResearchSectionRequest] = Field(
        ...,
        min_length=1,
        max_length=MAX_SECTIONS_COUNT,
        description="Structured sections containing headings and key points.",
    )
    conclusion: str = Field(
        ...,
        max_length=MAX_SUMMARY_LENGTH,
        description="Final concluding synthesis.",
    )
    mode: str = Field(default="gemini", max_length=100, description="Generation mode identifier.")
    model: str = Field(
        default="gemini-4-hydrogen",
        max_length=150,
        description="Model identifier.",
    )
    sources: list[SaveResearchSourceRequest] = Field(
        default_factory=list,
        max_length=MAX_SOURCES_COUNT,
        description="Optional list of retrieved web search source references.",
    )
    knowledge_basis: str = Field(
        default="gemini_general_knowledge",
        max_length=100,
        description="Indicates whether retrieved web sources or general AI knowledge were used.",
    )
    web_search_used: bool = Field(
        default=False,
        description="True when live web search ran for this report.",
    )
    sources_opened_verified: bool = Field(
        default=False,
        description="Whether external source URLs were opened and independently verified.",
    )
    source_verification_note: str = Field(
        default="",
        max_length=MAX_VERIFICATION_NOTE_LENGTH,
        description="Human-readable disclosure on source verification limits.",
    )


class ResearchHistoryItemResponse(BaseModel):
    """Complete saved research report returned by history endpoints."""

    id: str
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
    created_at: datetime


class SaveResearchHistoryResponse(ResearchHistoryItemResponse):
    """Response returned when saving a research report to history."""

    saved: bool = True
    duplicate: bool = False


class ResearchHistoryListResponse(BaseModel):
    """Paginated list of saved research reports."""

    items: list[ResearchHistoryItemResponse]
    total: int
    limit: int
    offset: int
    has_more: bool


class DeleteHistoryResponse(BaseModel):
    """Confirmation returned after deleting a saved research report."""

    deleted: bool
    id: str
    message: str


def build_history_item_response(row: ResearchHistoryORM) -> ResearchHistoryItemResponse:
    """Convert a ResearchHistoryORM database row into a Pydantic response model."""
    report = orm_to_research_report(row)
    return ResearchHistoryItemResponse(
        id=row.id,
        question=report.question,
        title=report.title,
        request_summary=report.request_summary,
        sections=[
            ResearchSectionResponse(
                heading=sec.heading,
                key_points=sec.key_points,
            )
            for sec in report.sections
        ],
        conclusion=report.conclusion,
        mode=report.mode,
        model=report.model,
        sources=[
            ResearchSourceResponse(
                title=src.title,
                url=src.url,
                description=src.description,
                provider=src.provider,
            )
            for src in report.sources
        ],
        knowledge_basis=report.knowledge_basis,
        web_search_used=report.web_search_used,
        sources_opened_verified=report.sources_opened_verified,
        source_verification_note=report.source_verification_note,
        created_at=ensure_utc(row.created_at),
    )


@router.post(
    "/history",
    response_model=SaveResearchHistoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Save a research report to persistent history (deduplicated)",
    responses={
        200: {"description": "Identical research report already exists; returned existing record."},
        400: {"description": "Report payload failed validation."},
        401: {"description": "Missing or invalid authentication token."},
        500: {"description": "Database persistence failed."},
        503: {"description": "Authentication service is unavailable."},
    },
)
def save_history_record(
    payload: SaveResearchHistoryRequest,
    response: Response,
    current_user: AuthenticatedUser = Depends(get_current_user),
    repo: HistoryRepository = Depends(get_history_repository),
) -> SaveResearchHistoryResponse:
    """Persist a structured research report while avoiding duplicate identical records."""
    report = ResearchReport(
        question=payload.question,
        title=payload.title,
        request_summary=payload.request_summary,
        sections=[
            ResearchSection(heading=sec.heading, key_points=sec.key_points)
            for sec in payload.sections
        ],
        conclusion=payload.conclusion,
        mode=payload.mode,
        model=payload.model,
        sources=[
            ResearchSource(
                title=src.title,
                url=src.url,
                description=src.description,
                provider=src.provider,
            )
            for src in payload.sources
        ],
        knowledge_basis=payload.knowledge_basis,
        web_search_used=payload.web_search_used,
        sources_opened_verified=payload.sources_opened_verified,
        source_verification_note=payload.source_verification_note,
    )

    try:
        record, created = repo.save_research_report(report, owner_user_id=current_user.user_id)
    except Exception as exc:
        map_db_exception(exc)

    if not created:
        response.status_code = status.HTTP_200_OK

    item = build_history_item_response(record)
    return SaveResearchHistoryResponse(
        **item.model_dump(),
        saved=True,
        duplicate=not created,
    )


@router.get(
    "/history",
    response_model=ResearchHistoryListResponse,
    summary="List saved research history with pagination",
    responses={
        400: {"description": "Pagination parameters are invalid."},
        401: {"description": "Missing or invalid authentication token."},
        500: {"description": "Database query failed."},
        503: {"description": "Authentication service is unavailable."},
    },
)
def list_history_records(
    limit: int = Query(default=20, ge=1, le=100, description="Maximum records per page (1-100)."),
    offset: int = Query(default=0, ge=0, description="Number of records to skip."),
    current_user: AuthenticatedUser = Depends(get_current_user),
    repo: HistoryRepository = Depends(get_history_repository),
) -> ResearchHistoryListResponse:
    """Return paginated saved research reports ordered newest-first."""
    try:
        rows, total = repo.list_research_history(
            owner_user_id=current_user.user_id,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        map_db_exception(exc)

    return ResearchHistoryListResponse(
        items=[build_history_item_response(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(rows)) < total,
    )


@router.get(
    "/history/{research_id}",
    response_model=ResearchHistoryItemResponse,
    summary="Retrieve one complete saved research report by ID",
    responses={
        400: {"description": "Invalid research ID format."},
        401: {"description": "Missing or invalid authentication token."},
        404: {"description": "Research record not found."},
        500: {"description": "Database query failed."},
        503: {"description": "Authentication service is unavailable."},
    },
)
def get_history_record(
    research_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    repo: HistoryRepository = Depends(get_history_repository),
) -> ResearchHistoryItemResponse:
    """Fetch a single saved research report by its unique UUID."""
    try:
        row = repo.get_research_by_id(research_id, owner_user_id=current_user.user_id)
    except Exception as exc:
        map_db_exception(exc)
    return build_history_item_response(row)


@router.delete(
    "/history/{research_id}",
    response_model=DeleteHistoryResponse,
    summary="Delete a saved research history record by ID",
    responses={
        400: {"description": "Invalid research ID format."},
        401: {"description": "Missing or invalid authentication token."},
        404: {"description": "Research record not found."},
        500: {"description": "Database deletion failed."},
        503: {"description": "Authentication service is unavailable."},
    },
)
def delete_history_record(
    research_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    repo: HistoryRepository = Depends(get_history_repository),
) -> DeleteHistoryResponse:
    """Delete one saved research report from the database."""
    try:
        deleted_id = repo.delete_research_by_id(research_id, owner_user_id=current_user.user_id)
    except Exception as exc:
        map_db_exception(exc)

    return DeleteHistoryResponse(
        deleted=True,
        id=deleted_id,
        message="Research history record deleted.",
    )
