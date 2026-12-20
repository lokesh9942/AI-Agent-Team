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

from app.core.config import Settings, get_settings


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
    is_sqlite = resolved_url.startswith("sqlite:")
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
    except (SQLAlchemyError, OSError, ValueError) as exc:
        raise DatabaseError("Unable to initialize the database engine.") from exc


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


def init_database(
    settings: Settings | None = None,
    *,
    database_url: str | None = None,
) -> Engine:
    """Create all database tables if they do not exist yet and return the Engine."""
    # Ensure ORM models are registered on Base.metadata before create_all.
    import app.db.models  # noqa: F401

    resolved_url = _resolve_target_url(settings, database_url=database_url)
    engine = get_engine(settings, database_url=database_url)

    try:
        Base.metadata.create_all(bind=engine)
    except (SQLAlchemyError, OSError) as exc:
        raise DatabaseError("Failed to initialize database tables.") from exc

    with _LOCK:
        _INITIALIZED_URLS.add(resolved_url)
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
