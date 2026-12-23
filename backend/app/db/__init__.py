"""Database package exports for SQLite + SQLAlchemy persistence (Day 10)."""

from app.db.database import (
    Base,
    DatabaseError,
    DatabaseValidationError,
    InvalidIdentifierError,
    RecordNotFoundError,
    get_db_session,
    get_engine,
    get_session_factory,
    init_database,
    reset_database_cache,
)
from app.db.models import (
    ConversationMessageORM,
    ConversationORM,
    MessageRole,
    ResearchHistoryORM,
    WorkflowSnapshotORM,
)
from app.db.repository import (
    MAX_MESSAGE_CONTENT_LENGTH,
    MAX_RESEARCH_TITLE_LENGTH,
    MAX_TITLE_LENGTH,
    HistoryRepository,
    compute_research_content_hash,
    ensure_utc,
    orm_to_research_report,
    validate_non_empty_text,
    validate_uuid_str,
)

__all__ = [
    "Base",
    "ConversationMessageORM",
    "ConversationORM",
    "DatabaseError",
    "DatabaseValidationError",
    "HistoryRepository",
    "InvalidIdentifierError",
    "MAX_MESSAGE_CONTENT_LENGTH",
    "MAX_RESEARCH_TITLE_LENGTH",
    "MAX_TITLE_LENGTH",
    "MessageRole",
    "RecordNotFoundError",
    "ResearchHistoryORM",
    "WorkflowSnapshotORM",
    "compute_research_content_hash",
    "ensure_utc",
    "get_db_session",
    "get_engine",
    "get_session_factory",
    "init_database",
    "orm_to_research_report",
    "reset_database_cache",
    "validate_non_empty_text",
    "validate_uuid_str",
]
