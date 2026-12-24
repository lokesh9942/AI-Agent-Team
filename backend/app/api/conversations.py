"""API routes for persistent multi-turn conversation and message history (Day 10)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from app.api.dependencies import get_current_user, get_history_repository, map_db_exception
from app.api.workflow import WorkflowResponse
from app.core import AuthenticatedUser
from app.db import (
    ConversationMessageORM,
    HistoryRepository,
    MessageRole,
    ensure_utc,
)

router = APIRouter(tags=["Conversations"])


class CreateConversationRequest(BaseModel):
    """Request body accepted by POST /conversations."""

    title: str = Field(
        ...,
        description="Short descriptive title for the study/research conversation.",
        examples=["Photosynthesis Study Session"],
    )


class AddMessageRequest(BaseModel):
    """Request body accepted by POST /conversations/{conversation_id}/messages."""

    role: MessageRole = Field(
        ...,
        description="Author role ('user', 'assistant', or 'system').",
        examples=[MessageRole.USER],
    )
    content: str = Field(
        ...,
        description="Non-empty message text content.",
        examples=["Can you summarize how the Calvin cycle works?"],
    )
    research_id: str | None = Field(
        default=None,
        description="Optional linked research_history UUID.",
        examples=[None],
    )
    workflow: WorkflowResponse | None = Field(
        default=None,
        description="Optional multi-agent workflow snapshot (study notes, review scorecard, stages).",
    )


class MessageResponse(BaseModel):
    """One chronological message stored in a conversation."""

    id: str
    conversation_id: str
    sequence: int
    role: MessageRole
    content: str
    research_id: str | None = None
    workflow: WorkflowResponse | None = None
    created_at: datetime


class ConversationSummaryResponse(BaseModel):
    """Summary metadata for a stored conversation."""

    id: str
    title: str
    message_count: int
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    """Paginated list of stored conversations ordered by most recently updated."""

    items: list[ConversationSummaryResponse]
    total: int
    limit: int
    offset: int
    has_more: bool


class ConversationDetailResponse(BaseModel):
    """Full conversation metadata paired with chronological messages."""

    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    messages: list[MessageResponse]


class ConversationMessagesResponse(BaseModel):
    """Chronological list of messages for a single conversation."""

    conversation_id: str
    total: int
    messages: list[MessageResponse]


class DeleteConversationResponse(BaseModel):
    """Confirmation returned when deleting a conversation."""

    deleted: bool
    id: str
    message: str


def _build_message_response(msg: ConversationMessageORM) -> MessageResponse:
    workflow_obj: WorkflowResponse | None = None
    if msg.workflow_snapshot is not None:
        workflow_obj = WorkflowResponse.model_validate(msg.workflow_snapshot.workflow_json).model_copy(
            update={
                "research_id": msg.research_id,
                "saved_to_history": bool(msg.research_id),
                "conversation_id": msg.conversation_id,
            }
        )
    return MessageResponse(
        id=msg.id,
        conversation_id=msg.conversation_id,
        sequence=msg.sequence,
        role=MessageRole(msg.role),
        content=msg.content,
        research_id=msg.research_id,
        workflow=workflow_obj,
        created_at=ensure_utc(msg.created_at),
    )


@router.post(
    "/conversations",
    response_model=ConversationSummaryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new conversation",
    responses={
        400: {"description": "Conversation title is blank or exceeds maximum length."},
        401: {"description": "Missing or invalid authentication token."},
        500: {"description": "Database persistence failed."},
        503: {"description": "Authentication service is unavailable."},
    },
)
def create_conversation(
    payload: CreateConversationRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    repo: HistoryRepository = Depends(get_history_repository),
) -> ConversationSummaryResponse:
    """Create a new study or research conversation."""
    try:
        conv = repo.create_conversation(payload.title, owner_user_id=current_user.user_id)
    except Exception as exc:
        map_db_exception(exc)

    return ConversationSummaryResponse(
        id=conv.id,
        title=conv.title,
        message_count=0,
        created_at=ensure_utc(conv.created_at),
        updated_at=ensure_utc(conv.updated_at),
    )


@router.get(
    "/conversations",
    response_model=ConversationListResponse,
    summary="List previous conversations",
    responses={
        400: {"description": "Pagination parameters are invalid."},
        401: {"description": "Missing or invalid authentication token."},
        500: {"description": "Database query failed."},
        503: {"description": "Authentication service is unavailable."},
    },
)
def list_conversations(
    limit: int = Query(default=20, ge=1, le=100, description="Maximum conversations per page."),
    offset: int = Query(default=0, ge=0, description="Number of conversations to skip."),
    current_user: AuthenticatedUser = Depends(get_current_user),
    repo: HistoryRepository = Depends(get_history_repository),
) -> ConversationListResponse:
    """Return stored conversations ordered by most recently updated."""
    try:
        rows, total = repo.list_conversations(
            owner_user_id=current_user.user_id,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        map_db_exception(exc)

    return ConversationListResponse(
        items=[
            ConversationSummaryResponse(
                id=conv.id,
                title=conv.title,
                message_count=msg_count,
                created_at=ensure_utc(conv.created_at),
                updated_at=ensure_utc(conv.updated_at),
            )
            for conv, msg_count in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(rows)) < total,
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
    summary="Get one conversation and its chronological messages",
    responses={
        400: {"description": "Invalid conversation ID format."},
        401: {"description": "Missing or invalid authentication token."},
        404: {"description": "Conversation not found."},
        500: {"description": "Database query failed."},
        503: {"description": "Authentication service is unavailable."},
    },
)
def get_conversation_detail(
    conversation_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    repo: HistoryRepository = Depends(get_history_repository),
) -> ConversationDetailResponse:
    """Return one conversation along with all of its messages in chronological order."""
    try:
        conv = repo.get_conversation(conversation_id, owner_user_id=current_user.user_id)
        msgs = repo.get_conversation_messages(conversation_id, owner_user_id=current_user.user_id)
    except Exception as exc:
        map_db_exception(exc)

    return ConversationDetailResponse(
        id=conv.id,
        title=conv.title,
        created_at=ensure_utc(conv.created_at),
        updated_at=ensure_utc(conv.updated_at),
        messages=[_build_message_response(m) for m in msgs],
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a message to a conversation",
    responses={
        400: {"description": "Invalid conversation ID, role, or empty message content."},
        401: {"description": "Missing or invalid authentication token."},
        404: {"description": "Conversation not found."},
        500: {"description": "Database persistence failed."},
        503: {"description": "Authentication service is unavailable."},
    },
)
def add_conversation_message(
    conversation_id: str,
    payload: AddMessageRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    repo: HistoryRepository = Depends(get_history_repository),
) -> MessageResponse:
    """Append a user, assistant, or system message to an existing conversation."""
    workflow_payload: dict[str, object] | None = None
    if payload.workflow is not None:
        stored_wf = payload.workflow
        if payload.research_id is not None and stored_wf.research_report is not None:
            stored_wf = stored_wf.model_copy(update={"research_report": None})
        workflow_payload = stored_wf.model_dump(mode="json")

    try:
        msg = repo.add_message(
            conversation_id,
            payload.role,
            payload.content,
            owner_user_id=current_user.user_id,
            research_id=payload.research_id,
            workflow_payload=workflow_payload,
        )
    except Exception as exc:
        map_db_exception(exc)

    return _build_message_response(msg)


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=ConversationMessagesResponse,
    summary="Retrieve messages for a conversation in chronological order",
    responses={
        400: {"description": "Invalid conversation ID format."},
        401: {"description": "Missing or invalid authentication token."},
        404: {"description": "Conversation not found."},
        500: {"description": "Database query failed."},
        503: {"description": "Authentication service is unavailable."},
    },
)
def list_conversation_messages(
    conversation_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    repo: HistoryRepository = Depends(get_history_repository),
) -> ConversationMessagesResponse:
    """Return all messages in a conversation ordered chronologically."""
    try:
        messages = repo.get_conversation_messages(
            conversation_id,
            owner_user_id=current_user.user_id,
        )
    except Exception as exc:
        map_db_exception(exc)

    return ConversationMessagesResponse(
        conversation_id=conversation_id,
        total=len(messages),
        messages=[_build_message_response(m) for m in messages],
    )


@router.delete(
    "/conversations/{conversation_id}",
    response_model=DeleteConversationResponse,
    summary="Delete a conversation and all of its messages",
    responses={
        400: {"description": "Invalid conversation ID format."},
        401: {"description": "Missing or invalid authentication token."},
        404: {"description": "Conversation not found."},
        500: {"description": "Database deletion failed."},
        503: {"description": "Authentication service is unavailable."},
    },
)
def delete_conversation_record(
    conversation_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    repo: HistoryRepository = Depends(get_history_repository),
) -> DeleteConversationResponse:
    """Delete a conversation and its chronological messages."""
    try:
        deleted_id = repo.delete_conversation(
            conversation_id,
            owner_user_id=current_user.user_id,
        )
    except Exception as exc:
        map_db_exception(exc)

    return DeleteConversationResponse(
        deleted=True,
        id=deleted_id,
        message="Conversation deleted.",
    )
