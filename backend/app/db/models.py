"""SQLAlchemy ORM models for research history and conversation tracking (Day 10)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MessageRole(str, Enum):
    """Allowed author roles inside a saved study/research conversation."""

    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class ResearchHistoryORM(Base):
    """Persistent storage for structured ResearchReport records."""

    __tablename__ = "research_history"
    __table_args__ = (
        UniqueConstraint(
            "owner_user_id",
            "content_hash",
            name="uq_research_history_owner_content_hash",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    owner_user_id: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        index=True,
    )
    content_hash: Mapped[str] = mapped_column(
        String(64),
        index=True,
        nullable=False,
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    request_summary: Mapped[str] = mapped_column(Text, nullable=False)
    sections_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    conclusion: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(String(100), nullable=False)
    model: Mapped[str] = mapped_column(String(150), nullable=False)
    web_search_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sources_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    knowledge_basis: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        default="gemini_general_knowledge",
    )
    sources_opened_verified: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )
    source_verification_note: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
        default=_utc_now,
    )


class ConversationORM(Base):
    """Persistent conversation container for multi-turn research and study sessions."""

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    owner_user_id: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
        default=_utc_now,
    )

    messages: Mapped[list["ConversationMessageORM"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ConversationMessageORM.sequence.asc()",
    )


class ConversationMessageORM(Base):
    """One chronological message belonging to a ConversationORM."""

    __tablename__ = "conversation_messages"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    conversation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    research_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("research_history.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
        default=_utc_now,
    )

    conversation: Mapped[ConversationORM] = relationship(back_populates="messages")
    workflow_snapshot: Mapped["WorkflowSnapshotORM | None"] = relationship(
        back_populates="message",
        cascade="all, delete-orphan",
        uselist=False,
    )


class WorkflowSnapshotORM(Base):
    """Persistent workflow metadata (study notes, review scorecard, stages) for a message."""

    __tablename__ = "workflow_snapshots"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    message_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("conversation_messages.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    research_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("research_history.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    workflow_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
    )

    message: Mapped[ConversationMessageORM] = relationship(back_populates="workflow_snapshot")
