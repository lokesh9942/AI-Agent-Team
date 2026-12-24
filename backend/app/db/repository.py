"""Repository layer for research history and conversation persistence (Day 10)."""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.agents.models import ResearchReport, ResearchSection, ResearchSource
from app.db.database import (
    DatabaseError,
    DatabaseValidationError,
    InvalidIdentifierError,
    RecordNotFoundError,
)
from app.db.models import (
    ConversationMessageORM,
    ConversationORM,
    MessageRole,
    ResearchHistoryORM,
    WorkflowSnapshotORM,
)
from app.services.web_search import is_valid_http_url

MAX_TITLE_LENGTH = 255
MAX_RESEARCH_TITLE_LENGTH = 500
MAX_MESSAGE_CONTENT_LENGTH = 50000
MAX_OWNER_USER_ID_LENGTH = 128

_TIMESTAMP_LOCK = threading.Lock()
_LAST_TIMESTAMP: datetime | None = None


def validate_owner_user_id(raw_owner_id: Any) -> str:
    """Validate an authenticated Clerk owner_user_id (non-empty, bounded, no control chars)."""
    if not isinstance(raw_owner_id, str):
        raise DatabaseValidationError("owner_user_id must be a non-empty string.")
    cleaned = raw_owner_id.strip()
    if not cleaned:
        raise DatabaseValidationError("owner_user_id cannot be empty.")
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise DatabaseValidationError("owner_user_id cannot contain whitespace or control characters.")
    if len(cleaned) > MAX_OWNER_USER_ID_LENGTH:
        raise DatabaseValidationError(f"owner_user_id cannot exceed {MAX_OWNER_USER_ID_LENGTH} characters.")
    return cleaned


def _monotonic_utc_now() -> datetime:
    """Return a strictly increasing UTC timestamp so fast consecutive inserts keep deterministic order."""
    global _LAST_TIMESTAMP
    now = datetime.now(timezone.utc)
    with _TIMESTAMP_LOCK:
        if _LAST_TIMESTAMP is not None and now <= _LAST_TIMESTAMP:
            now = _LAST_TIMESTAMP + timedelta(microseconds=1)
        _LAST_TIMESTAMP = now
    return now


def ensure_utc(dt: datetime) -> datetime:
    """Attach UTC tzinfo when SQLite returns a timezone-naive datetime."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def validate_uuid_str(raw_id: Any, *, field_name: str = "ID") -> str:
    """Validate and normalize a UUID string."""
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise InvalidIdentifierError(f"{field_name} must be a non-empty UUID string.")
    try:
        return str(uuid.UUID(raw_id.strip()))
    except (ValueError, AttributeError, TypeError) as exc:
        raise InvalidIdentifierError(f"Invalid {field_name} format. Expected a valid UUID.") from exc


def validate_non_empty_text(
    value: Any,
    *,
    field_name: str,
    max_length: int | None = None,
    collapse_whitespace: bool = False,
) -> str:
    """Ensure a string input is non-empty and within bounded length."""
    if not isinstance(value, str):
        raise DatabaseValidationError(f"{field_name} must be a text string.")
    cleaned = " ".join(value.split()) if collapse_whitespace else value.strip()
    if not cleaned:
        raise DatabaseValidationError(f"{field_name} cannot be empty.")
    if max_length is not None and len(cleaned) > max_length:
        raise DatabaseValidationError(f"{field_name} cannot exceed {max_length} characters.")
    return cleaned


def _normalize_sections(sections: list[ResearchSection]) -> list[dict[str, Any]]:
    """Validate and serialize ResearchSection objects for JSON storage."""
    if not isinstance(sections, list) or not sections:
        raise DatabaseValidationError("Research report must contain at least one section.")

    normalized: list[dict[str, Any]] = []
    for section in sections:
        heading = validate_non_empty_text(
            getattr(section, "heading", None),
            field_name="section.heading",
            collapse_whitespace=True,
        )
        raw_points = getattr(section, "key_points", None)
        if not isinstance(raw_points, list):
            raise DatabaseValidationError("section.key_points must be a list of strings.")
        points = [
            " ".join(point.split())
            for point in raw_points
            if isinstance(point, str) and point.strip()
        ]
        if not points:
            raise DatabaseValidationError(
                f"Section '{heading}' must contain at least one non-empty key point."
            )
        normalized.append({"heading": heading, "key_points": points})
    return normalized


def _normalize_sources(sources: list[ResearchSource]) -> list[dict[str, Any]]:
    """Validate and serialize ResearchSource references while preserving original URLs."""
    if not isinstance(sources, list):
        raise DatabaseValidationError("sources must be a list.")

    normalized: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for src in sources:
        raw_url = getattr(src, "url", None)
        if not is_valid_http_url(raw_url):
            raise DatabaseValidationError("Every source reference must have a valid http/https URL.")
        original_url = raw_url.strip()
        if original_url in seen_urls:
            continue
        seen_urls.add(original_url)
        title = validate_non_empty_text(
            getattr(src, "title", None),
            field_name="source.title",
            collapse_whitespace=True,
        )
        raw_desc = getattr(src, "description", "")
        description = " ".join(str(raw_desc).split()) if raw_desc is not None else ""
        raw_provider = getattr(src, "provider", "tavily")
        provider = " ".join(str(raw_provider or "tavily").split()) or "tavily"
        normalized.append(
            {
                "title": title,
                "url": original_url,
                "description": description,
                "provider": provider,
            }
        )
    return normalized


def compute_research_content_hash(
    *,
    question: str,
    title: str,
    request_summary: str,
    sections_payload: list[dict[str, Any]],
    conclusion: str,
    mode: str,
    model: str,
    web_search_used: bool,
    sources_payload: list[dict[str, Any]],
    knowledge_basis: str,
    sources_opened_verified: bool,
    source_verification_note: str,
) -> str:
    """Compute a stable SHA-256 fingerprint to avoid saving duplicate identical reports."""
    canonical = {
        "question": question,
        "title": title,
        "request_summary": request_summary,
        "sections": sections_payload,
        "conclusion": conclusion,
        "mode": mode,
        "model": model,
        "web_search_used": bool(web_search_used),
        "sources": sources_payload,
        "knowledge_basis": knowledge_basis,
        "sources_opened_verified": bool(sources_opened_verified),
        "source_verification_note": source_verification_note,
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def orm_to_research_report(row: ResearchHistoryORM) -> ResearchReport:
    """Reconstruct a domain ResearchReport dataclass from a stored ORM record."""
    return ResearchReport(
        question=row.question,
        title=row.title,
        request_summary=row.request_summary,
        sections=[
            ResearchSection(
                heading=str(item["heading"]),
                key_points=[str(pt) for pt in item.get("key_points", [])],
            )
            for item in (row.sections_json or [])
        ],
        conclusion=row.conclusion,
        mode=row.mode,
        model=row.model,
        sources=[
            ResearchSource(
                title=str(src["title"]),
                url=str(src["url"]),
                description=str(src.get("description", "")),
                provider=str(src.get("provider", "tavily")),
            )
            for src in (row.sources_json or [])
        ],
        knowledge_basis=row.knowledge_basis,
        web_search_used=bool(row.web_search_used),
        sources_opened_verified=bool(row.sources_opened_verified),
        source_verification_note=row.source_verification_note or "",
    )


class HistoryRepository:
    """Encapsulates all database operations for research history and conversations."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _safe_rollback(self) -> None:
        try:
            self.session.rollback()
        except SQLAlchemyError:
            pass

    def save_research_report(
        self,
        report: ResearchReport,
        *,
        owner_user_id: str,
        commit: bool = True,
    ) -> tuple[ResearchHistoryORM, bool]:
        """Persist a ResearchReport owned by owner_user_id with per-user deduplication."""
        if not isinstance(report, ResearchReport):
            raise DatabaseValidationError("report must be a ResearchReport instance.")
        owner_id = validate_owner_user_id(owner_user_id)

        question = validate_non_empty_text(
            report.question,
            field_name="question",
            collapse_whitespace=True,
        )
        title = validate_non_empty_text(
            report.title,
            field_name="title",
            max_length=MAX_RESEARCH_TITLE_LENGTH,
            collapse_whitespace=True,
        )
        request_summary = validate_non_empty_text(
            report.request_summary,
            field_name="request_summary",
            collapse_whitespace=True,
        )
        sections_payload = _normalize_sections(report.sections)
        conclusion = validate_non_empty_text(
            report.conclusion,
            field_name="conclusion",
            collapse_whitespace=True,
        )
        mode = validate_non_empty_text(
            report.mode,
            field_name="mode",
            max_length=100,
            collapse_whitespace=True,
        )
        model = validate_non_empty_text(
            report.model,
            field_name="model",
            max_length=150,
            collapse_whitespace=True,
        )
        knowledge_basis = validate_non_empty_text(
            report.knowledge_basis,
            field_name="knowledge_basis",
            max_length=100,
            collapse_whitespace=True,
        )
        sources_payload = _normalize_sources(report.sources)
        verification_note = (
            " ".join(report.source_verification_note.split())
            if isinstance(report.source_verification_note, str)
            else ""
        )

        content_hash = compute_research_content_hash(
            question=question,
            title=title,
            request_summary=request_summary,
            sections_payload=sections_payload,
            conclusion=conclusion,
            mode=mode,
            model=model,
            web_search_used=bool(report.web_search_used),
            sources_payload=sources_payload,
            knowledge_basis=knowledge_basis,
            sources_opened_verified=bool(report.sources_opened_verified),
            source_verification_note=verification_note,
        )

        try:
            existing = self.session.execute(
                select(ResearchHistoryORM).where(
                    ResearchHistoryORM.owner_user_id == owner_id,
                    ResearchHistoryORM.content_hash == content_hash,
                )
            ).scalar_one_or_none()
            if existing is not None:
                return existing, False

            record = ResearchHistoryORM(
                id=str(uuid.uuid4()),
                owner_user_id=owner_id,
                content_hash=content_hash,
                question=question,
                title=title,
                request_summary=request_summary,
                sections_json=sections_payload,
                conclusion=conclusion,
                mode=mode,
                model=model,
                web_search_used=bool(report.web_search_used),
                sources_json=sources_payload,
                knowledge_basis=knowledge_basis,
                sources_opened_verified=bool(report.sources_opened_verified),
                source_verification_note=verification_note,
                created_at=_monotonic_utc_now(),
            )
            self.session.add(record)
            if commit:
                self.session.commit()
                self.session.refresh(record)
            else:
                self.session.flush()
            return record, True
        except IntegrityError as exc:
            self._safe_rollback()
            try:
                existing_after = self.session.execute(
                    select(ResearchHistoryORM).where(
                        ResearchHistoryORM.owner_user_id == owner_id,
                        ResearchHistoryORM.content_hash == content_hash,
                    )
                ).scalar_one_or_none()
                if existing_after is not None:
                    return existing_after, False
            except SQLAlchemyError:
                pass
            raise DatabaseError("Unable to save research history record due to a constraint error.") from exc
        except SQLAlchemyError as exc:
            self._safe_rollback()
            raise DatabaseError("Failed to save research history record.") from exc

    def list_research_history(
        self,
        *,
        owner_user_id: str,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ResearchHistoryORM], int]:
        """Return paginated research history owned by owner_user_id ordered newest-first."""
        owner_id = validate_owner_user_id(owner_user_id)
        if isinstance(limit, bool) or not (1 <= limit <= 100):
            raise DatabaseValidationError("limit must be between 1 and 100.")
        if isinstance(offset, bool) or offset < 0:
            raise DatabaseValidationError("offset must be 0 or greater.")

        try:
            total = int(
                self.session.execute(
                    select(func.count())
                    .select_from(ResearchHistoryORM)
                    .where(ResearchHistoryORM.owner_user_id == owner_id)
                ).scalar_one()
            )
            rows = list(
                self.session.execute(
                    select(ResearchHistoryORM)
                    .where(ResearchHistoryORM.owner_user_id == owner_id)
                    .order_by(ResearchHistoryORM.created_at.desc(), ResearchHistoryORM.id.desc())
                    .offset(offset)
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            return rows, total
        except SQLAlchemyError as exc:
            raise DatabaseError("Failed to load research history.") from exc

    def get_research_by_id(
        self,
        research_id: str,
        *,
        owner_user_id: str,
    ) -> ResearchHistoryORM:
        """Fetch one saved research report owned by owner_user_id."""
        owner_id = validate_owner_user_id(owner_user_id)
        normalized_id = validate_uuid_str(research_id, field_name="research_id")
        try:
            record = self.session.execute(
                select(ResearchHistoryORM).where(
                    ResearchHistoryORM.id == normalized_id,
                    ResearchHistoryORM.owner_user_id == owner_id,
                )
            ).scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise DatabaseError("Failed to retrieve the requested research record.") from exc
        if record is None:
            raise RecordNotFoundError(f"Research record '{normalized_id}' was not found.")
        return record

    def delete_research_by_id(
        self,
        research_id: str,
        *,
        owner_user_id: str,
        commit: bool = True,
    ) -> str:
        """Delete one saved research report owned by owner_user_id."""
        owner_id = validate_owner_user_id(owner_user_id)
        normalized_id = validate_uuid_str(research_id, field_name="research_id")
        try:
            record = self.session.execute(
                select(ResearchHistoryORM).where(
                    ResearchHistoryORM.id == normalized_id,
                    ResearchHistoryORM.owner_user_id == owner_id,
                )
            ).scalar_one_or_none()
            if record is None:
                raise RecordNotFoundError(f"Research record '{normalized_id}' was not found.")
            self.session.delete(record)
            if commit:
                self.session.commit()
            else:
                self.session.flush()
            return normalized_id
        except RecordNotFoundError:
            raise
        except SQLAlchemyError as exc:
            self._safe_rollback()
            raise DatabaseError("Failed to delete the research record.") from exc

    def create_conversation(
        self,
        title: str,
        *,
        owner_user_id: str,
        commit: bool = True,
    ) -> ConversationORM:
        """Create a new study/research conversation owned by owner_user_id."""
        owner_id = validate_owner_user_id(owner_user_id)
        clean_title = validate_non_empty_text(
            title,
            field_name="title",
            max_length=MAX_TITLE_LENGTH,
            collapse_whitespace=True,
        )
        now = _monotonic_utc_now()
        conversation = ConversationORM(
            id=str(uuid.uuid4()),
            owner_user_id=owner_id,
            title=clean_title,
            created_at=now,
            updated_at=now,
        )
        try:
            self.session.add(conversation)
            if commit:
                self.session.commit()
                self.session.refresh(conversation)
            else:
                self.session.flush()
            return conversation
        except SQLAlchemyError as exc:
            self._safe_rollback()
            raise DatabaseError("Failed to create conversation.") from exc

    def list_conversations(
        self,
        *,
        owner_user_id: str,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[tuple[ConversationORM, int]], int]:
        """List conversations owned by owner_user_id ordered by most recently updated."""
        owner_id = validate_owner_user_id(owner_user_id)
        if isinstance(limit, bool) or not (1 <= limit <= 100):
            raise DatabaseValidationError("limit must be between 1 and 100.")
        if isinstance(offset, bool) or offset < 0:
            raise DatabaseValidationError("offset must be 0 or greater.")

        try:
            total = int(
                self.session.execute(
                    select(func.count())
                    .select_from(ConversationORM)
                    .where(ConversationORM.owner_user_id == owner_id)
                ).scalar_one()
            )
            msg_count_expr = func.count(ConversationMessageORM.id).label("message_count")
            stmt = (
                select(ConversationORM, msg_count_expr)
                .outerjoin(
                    ConversationMessageORM,
                    ConversationMessageORM.conversation_id == ConversationORM.id,
                )
                .where(ConversationORM.owner_user_id == owner_id)
                .group_by(ConversationORM.id)
                .order_by(ConversationORM.updated_at.desc(), ConversationORM.created_at.desc())
                .offset(offset)
                .limit(limit)
            )
            rows = self.session.execute(stmt).all()
            return [(row[0], int(row[1])) for row in rows], total
        except SQLAlchemyError as exc:
            raise DatabaseError("Failed to load conversations.") from exc

    def get_conversation(
        self,
        conversation_id: str,
        *,
        owner_user_id: str,
    ) -> ConversationORM:
        """Fetch one conversation record owned by owner_user_id."""
        owner_id = validate_owner_user_id(owner_user_id)
        normalized_id = validate_uuid_str(conversation_id, field_name="conversation_id")
        try:
            conversation = self.session.execute(
                select(ConversationORM).where(
                    ConversationORM.id == normalized_id,
                    ConversationORM.owner_user_id == owner_id,
                )
            ).scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise DatabaseError("Failed to retrieve conversation.") from exc
        if conversation is None:
            raise RecordNotFoundError(f"Conversation '{normalized_id}' was not found.")
        return conversation

    def add_message(
        self,
        conversation_id: str,
        role: MessageRole | str,
        content: str,
        *,
        owner_user_id: str,
        research_id: str | None = None,
        workflow_payload: dict[str, Any] | None = None,
        commit: bool = True,
    ) -> ConversationMessageORM:
        """Append a validated message (and optional workflow snapshot) to an owned conversation."""
        owner_id = validate_owner_user_id(owner_user_id)
        normalized_conv_id = validate_uuid_str(conversation_id, field_name="conversation_id")
        try:
            resolved_role = role if isinstance(role, MessageRole) else MessageRole(str(role).strip().lower())
        except ValueError as exc:
            allowed = ", ".join(r.value for r in MessageRole)
            raise DatabaseValidationError(f"role must be one of: {allowed}.") from exc

        clean_content = validate_non_empty_text(
            content,
            field_name="content",
            max_length=MAX_MESSAGE_CONTENT_LENGTH,
            collapse_whitespace=False,
        )
        normalized_research_id: str | None = None
        if research_id is not None:
            normalized_research_id = validate_uuid_str(research_id, field_name="research_id")
        if workflow_payload is not None and not isinstance(workflow_payload, dict):
            raise DatabaseValidationError("workflow snapshot must be a JSON object.")

        try:
            conversation = self.session.execute(
                select(ConversationORM).where(
                    ConversationORM.id == normalized_conv_id,
                    ConversationORM.owner_user_id == owner_id,
                )
            ).scalar_one_or_none()
            if conversation is None:
                raise RecordNotFoundError(f"Conversation '{normalized_conv_id}' was not found.")

            if normalized_research_id is not None:
                linked_report = self.session.execute(
                    select(ResearchHistoryORM).where(
                        ResearchHistoryORM.id == normalized_research_id,
                        ResearchHistoryORM.owner_user_id == owner_id,
                    )
                ).scalar_one_or_none()
                if linked_report is None:
                    raise RecordNotFoundError(
                        f"Research record '{normalized_research_id}' was not found."
                    )

            max_seq = self.session.execute(
                select(func.coalesce(func.max(ConversationMessageORM.sequence), 0)).where(
                    ConversationMessageORM.conversation_id == normalized_conv_id
                )
            ).scalar_one()
            now = _monotonic_utc_now()
            message_id = str(uuid.uuid4())
            message = ConversationMessageORM(
                id=message_id,
                conversation_id=normalized_conv_id,
                sequence=int(max_seq) + 1,
                role=resolved_role.value,
                content=clean_content,
                research_id=normalized_research_id,
                created_at=now,
            )
            if workflow_payload is not None:
                message.workflow_snapshot = WorkflowSnapshotORM(
                    id=str(uuid.uuid4()),
                    message_id=message_id,
                    research_id=normalized_research_id,
                    workflow_json=workflow_payload,
                    created_at=now,
                )
            conversation.updated_at = now
            self.session.add(message)
            if commit:
                self.session.commit()
                self.session.refresh(message)
            else:
                self.session.flush()
            return message
        except RecordNotFoundError:
            raise
        except SQLAlchemyError as exc:
            self._safe_rollback()
            raise DatabaseError("Failed to save conversation message.") from exc

    def get_conversation_messages(
        self,
        conversation_id: str,
        *,
        owner_user_id: str,
    ) -> list[ConversationMessageORM]:
        """Retrieve all messages in an owned conversation in strict chronological order."""
        owner_id = validate_owner_user_id(owner_user_id)
        normalized_conv_id = validate_uuid_str(conversation_id, field_name="conversation_id")
        try:
            conversation = self.session.execute(
                select(ConversationORM).where(
                    ConversationORM.id == normalized_conv_id,
                    ConversationORM.owner_user_id == owner_id,
                )
            ).scalar_one_or_none()
            if conversation is None:
                raise RecordNotFoundError(f"Conversation '{normalized_conv_id}' was not found.")
            return list(
                self.session.execute(
                    select(ConversationMessageORM)
                    .options(selectinload(ConversationMessageORM.workflow_snapshot))
                    .where(ConversationMessageORM.conversation_id == normalized_conv_id)
                    .order_by(
                        ConversationMessageORM.sequence.asc(),
                        ConversationMessageORM.created_at.asc(),
                    )
                )
                .scalars()
                .all()
            )
        except RecordNotFoundError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseError("Failed to retrieve conversation messages.") from exc

    def delete_conversation(
        self,
        conversation_id: str,
        *,
        owner_user_id: str,
        commit: bool = True,
    ) -> str:
        """Delete an owned conversation and cascade-delete its messages and snapshots."""
        owner_id = validate_owner_user_id(owner_user_id)
        normalized_conv_id = validate_uuid_str(conversation_id, field_name="conversation_id")
        try:
            conversation = self.session.execute(
                select(ConversationORM).where(
                    ConversationORM.id == normalized_conv_id,
                    ConversationORM.owner_user_id == owner_id,
                )
            ).scalar_one_or_none()
            if conversation is None:
                raise RecordNotFoundError(f"Conversation '{normalized_conv_id}' was not found.")
            self.session.delete(conversation)
            if commit:
                self.session.commit()
            else:
                self.session.flush()
            return normalized_conv_id
        except RecordNotFoundError:
            raise
        except SQLAlchemyError as exc:
            self._safe_rollback()
            raise DatabaseError("Failed to delete conversation.") from exc

    def persist_interaction(
        self,
        *,
        owner_user_id: str,
        report: ResearchReport | None,
        save_report: bool,
        conversation_id: str | None,
        user_question: str,
        assistant_content: str | None,
        workflow_payload: dict[str, Any] | None = None,
    ) -> tuple[str | None, bool, str | None]:
        """Atomically persist an owner-scoped research report, workflow snapshot, and/or messages."""
        owner_id = validate_owner_user_id(owner_user_id)
        saved_record_id: str | None = None
        report_created = False
        normalized_conv_id: str | None = None

        if conversation_id is not None:
            conversation = self.get_conversation(conversation_id, owner_user_id=owner_id)
            normalized_conv_id = conversation.id

        try:
            if save_report and report is not None:
                record, report_created = self.save_research_report(
                    report,
                    owner_user_id=owner_id,
                    commit=False,
                )
                saved_record_id = record.id

            if normalized_conv_id is not None:
                self.add_message(
                    normalized_conv_id,
                    MessageRole.USER,
                    user_question,
                    owner_user_id=owner_id,
                    commit=False,
                )
                if assistant_content and assistant_content.strip():
                    self.add_message(
                        normalized_conv_id,
                        MessageRole.ASSISTANT,
                        assistant_content,
                        owner_user_id=owner_id,
                        research_id=saved_record_id,
                        workflow_payload=workflow_payload,
                        commit=False,
                    )

            if (save_report and report is not None) or normalized_conv_id is not None:
                self.session.commit()
            return saved_record_id, report_created, normalized_conv_id
        except (RecordNotFoundError, InvalidIdentifierError, DatabaseValidationError):
            self._safe_rollback()
            raise
        except SQLAlchemyError as exc:
            self._safe_rollback()
            raise DatabaseError("Failed to persist interaction to the database.") from exc
