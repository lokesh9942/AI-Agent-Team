"""SQLAlchemy engine, startup initialization, and session management (Day 10)."""

from __future__ import annotations

import threading
import urllib.parse
from collections.abc import Generator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings, normalize_database_url


class DatabaseError(Exception):
    """Safe database exception that never exposes internal credentials, paths, or SQL details."""


class InvalidIdentifierError(ValueError):
    """Raised when a supplied resource identifier is not a valid UUID."""


class DatabaseValidationError(ValueError):
    """Raised when data supplied for persistence fails validation."""


class RecordNotFoundError(LookupError):
    """Raised when a requested history or conversation record does not exist."""


class Base(DeclarativeBase):
    """Shared declarative base class for all SQLAlchemy ORM tables."""


_LOCK = threading.Lock()
_ENGINE_CACHE: dict[str, Engine] = {}
_INITIALIZED_URLS: set[str] = set()


def _resolve_target_url(
    settings: Settings | None = None,
    *,
    database_url: str | None = None,
) -> str:
    """Resolve an effective SQLAlchemy URL from explicit args or current settings."""
    if database_url is not None:
        return Settings(database_url=database_url).resolved_database_url
    effective_settings = settings if settings is not None else get_settings()
    return effective_settings.resolved_database_url


def _ensure_sqlite_parent_directory(resolved_url: str) -> None:
    """Create the parent directory for a file-backed SQLite database when needed."""
    if not resolved_url.startswith("sqlite:///") or resolved_url == "sqlite:///:memory:":
        return
    parsed = urllib.parse.urlparse(resolved_url)
    raw_path = urllib.parse.unquote(parsed.path or "")
    # On Windows, URL paths for drive letters arrive like '/D:/folder/file.db'.
    if len(raw_path) >= 3 and raw_path[0] == "/" and raw_path[2] == ":":
        raw_path = raw_path[1:]
    if not raw_path or raw_path == ":memory:":
        return
    db_path = Path(raw_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)


def _create_engine_for_url(resolved_url: str) -> Engine:
    """Build a configured SQLAlchemy Engine for SQLite or another SQL backend."""
    is_sqlite = resolved_url.lower().startswith("sqlite:")
    try:
        if is_sqlite:
            _ensure_sqlite_parent_directory(resolved_url)
            engine_kwargs: dict[str, object] = {
                "connect_args": {"check_same_thread": False},
            }
            if ":memory:" in resolved_url:
                engine_kwargs["poolclass"] = StaticPool
            engine = create_engine(resolved_url, **engine_kwargs)

            @event.listens_for(engine, "connect")
            def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

            return engine

        return create_engine(resolved_url, pool_pre_ping=True)
    except (SQLAlchemyError, OSError, ValueError):
        raise DatabaseError("Unable to initialize the database engine.") from None


def get_engine(
    settings: Settings | None = None,
    *,
    database_url: str | None = None,
) -> Engine:
    """Return a cached SQLAlchemy Engine for the active database URL."""
    resolved_url = _resolve_target_url(settings, database_url=database_url)
    with _LOCK:
        cached = _ENGINE_CACHE.get(resolved_url)
        if cached is None:
            cached = _create_engine_for_url(resolved_url)
            _ENGINE_CACHE[resolved_url] = cached
        return cached


def _migrate_sqlite_schema_if_needed(engine: Engine) -> None:
    """Safely upgrade pre-Day-14 SQLite tables while preserving legacy unowned records."""
    if not str(engine.url).startswith("sqlite"):
        return

    raw_conn = engine.raw_connection()
    try:
        cur = raw_conn.cursor()
        tables = {
            row[0]
            for row in cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

        if "conversations" in tables:
            conv_cols = {
                row[1]
                for row in cur.execute("PRAGMA table_info('conversations')").fetchall()
            }
            if "owner_user_id" not in conv_cols:
                cur.execute("ALTER TABLE conversations ADD COLUMN owner_user_id VARCHAR(128)")
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS ix_conversations_owner_user_id "
                    "ON conversations (owner_user_id)"
                )
                raw_conn.commit()

        if "research_history" in tables:
            rh_cols = {
                row[1]
                for row in cur.execute("PRAGMA table_info('research_history')").fetchall()
            }
            has_owner_col = "owner_user_id" in rh_cols

            has_legacy_single_hash_unique = False
            has_composite_owner_hash_unique = False
            for idx_row in cur.execute("PRAGMA index_list('research_history')").fetchall():
                idx_name = str(idx_row[1])
                is_unique = bool(idx_row[2])
                if not is_unique:
                    continue
                escaped_idx = idx_name.replace('"', '""')
                idx_cols = [
                    str(col_row[2])
                    for col_row in cur.execute(f'PRAGMA index_info("{escaped_idx}")').fetchall()
                ]
                if idx_cols == ["content_hash"]:
                    has_legacy_single_hash_unique = True
                if len(idx_cols) == 2 and set(idx_cols) == {"owner_user_id", "content_hash"}:
                    has_composite_owner_hash_unique = True

            needs_rebuild = (
                (not has_owner_col)
                or has_legacy_single_hash_unique
                or (not has_composite_owner_hash_unique)
            )
            if needs_rebuild:
                # Ensure no transaction is active before disabling foreign keys temporarily.
                raw_conn.rollback()
                cur.execute("PRAGMA foreign_keys=OFF")
                fk_state = cur.execute("PRAGMA foreign_keys").fetchone()
                if fk_state and int(fk_state[0]) != 0:
                    raise DatabaseError("Unable to enter safe SQLite migration mode.")

                owner_select = "owner_user_id" if has_owner_col else "NULL"
                cur.execute("BEGIN IMMEDIATE")
                orig_count = int(
                    cur.execute("SELECT COUNT(*) FROM research_history").fetchone()[0]
                )
                cur.execute("DROP TABLE IF EXISTS _research_history_new")
                cur.execute(
                    """
                    CREATE TABLE _research_history_new (
                        id VARCHAR(36) NOT NULL,
                        owner_user_id VARCHAR(128),
                        content_hash VARCHAR(64) NOT NULL,
                        question TEXT NOT NULL,
                        title VARCHAR(500) NOT NULL,
                        request_summary TEXT NOT NULL,
                        sections_json JSON NOT NULL,
                        conclusion TEXT NOT NULL,
                        mode VARCHAR(100) NOT NULL,
                        model VARCHAR(150) NOT NULL,
                        web_search_used BOOLEAN NOT NULL,
                        sources_json JSON NOT NULL,
                        knowledge_basis VARCHAR(100) NOT NULL,
                        sources_opened_verified BOOLEAN NOT NULL,
                        source_verification_note TEXT NOT NULL,
                        created_at DATETIME NOT NULL,
                        PRIMARY KEY (id),
                        CONSTRAINT uq_research_history_owner_content_hash
                            UNIQUE (owner_user_id, content_hash)
                    )
                    """
                )
                cur.execute(
                    f"""
                    INSERT INTO _research_history_new (
                        id, owner_user_id, content_hash, question, title, request_summary,
                        sections_json, conclusion, mode, model, web_search_used,
                        sources_json, knowledge_basis, sources_opened_verified,
                        source_verification_note, created_at
                    )
                    SELECT
                        id, {owner_select}, content_hash, question, title, request_summary,
                        sections_json, conclusion, mode, model, web_search_used,
                        sources_json, knowledge_basis, sources_opened_verified,
                        source_verification_note, created_at
                    FROM research_history
                    """
                )
                new_count = int(
                    cur.execute("SELECT COUNT(*) FROM _research_history_new").fetchone()[0]
                )
                if new_count != orig_count:
                    raise DatabaseError("SQLite migration row-count verification failed.")

                cur.execute("DROP TABLE research_history")
                cur.execute("ALTER TABLE _research_history_new RENAME TO research_history")
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS ix_research_history_owner_user_id "
                    "ON research_history (owner_user_id)"
                )
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS ix_research_history_content_hash "
                    "ON research_history (content_hash)"
                )
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS ix_research_history_created_at "
                    "ON research_history (created_at)"
                )
                raw_conn.commit()

                cur.execute("PRAGMA foreign_keys=ON")
                violations = cur.execute("PRAGMA foreign_key_check").fetchall()
                if violations:
                    raise DatabaseError("SQLite migration detected foreign key integrity violations.")
    except DatabaseError:
        try:
            raw_conn.rollback()
        except Exception:
            pass
        raise
    except (SQLAlchemyError, OSError, ValueError, Exception) as exc:
        try:
            raw_conn.rollback()
        except Exception:
            pass
        raise DatabaseError("Failed to migrate SQLite database schema safely.") from exc
    finally:
        try:
            cur = raw_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
        except Exception:
            pass
        raw_conn.close()


def init_database(
    settings: Settings | None = None,
    *,
    database_url: str | None = None,
) -> Engine:
    """Safely migrate existing tables, create missing tables, and return the Engine."""
    # Ensure ORM models are registered on Base.metadata before create_all.
    import app.db.models  # noqa: F401

    resolved_url = _resolve_target_url(settings, database_url=database_url)
    engine = get_engine(settings, database_url=database_url)

    try:
        with _LOCK:
            _migrate_sqlite_schema_if_needed(engine)
            Base.metadata.create_all(bind=engine)
            _INITIALIZED_URLS.add(resolved_url)
    except DatabaseError:
        raise
    except (SQLAlchemyError, OSError):
        raise DatabaseError("Failed to initialize database tables.") from None

    return engine


def get_session_factory(
    settings: Settings | None = None,
    *,
    database_url: str | None = None,
) -> sessionmaker[Session]:
    """Return a sessionmaker bound to an initialized Engine."""
    resolved_url = _resolve_target_url(settings, database_url=database_url)
    with _LOCK:
        needs_init = resolved_url not in _INITIALIZED_URLS
    engine = (
        init_database(settings, database_url=database_url)
        if needs_init
        else get_engine(settings, database_url=database_url)
    )
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy Session."""
    session_factory = get_session_factory()
    session = session_factory()
    try:
        yield session
    except Exception:
        try:
            session.rollback()
        except SQLAlchemyError:
            pass
        raise
    finally:
        session.close()


def reset_database_cache() -> None:
    """Dispose cached engines (primarily for clean Windows temporary-DB cleanup in tests)."""
    with _LOCK:
        for engine in _ENGINE_CACHE.values():
            engine.dispose()
        _ENGINE_CACHE.clear()
        _INITIALIZED_URLS.clear()
