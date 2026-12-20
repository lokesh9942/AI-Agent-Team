"""Shared FastAPI dependencies and safe database error translation (Day 10)."""

from __future__ import annotations

from typing import NoReturn

from fastapi import Depends, HTTPException, status
from fastapi.params import Depends as DependsParam
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import (
    DatabaseError,
    DatabaseValidationError,
    HistoryRepository,
    InvalidIdentifierError,
    RecordNotFoundError,
    get_db_session,
)


def get_history_repository(session: Session = Depends(get_db_session)) -> HistoryRepository:
    """Provide a HistoryRepository backed by the active request database session."""
    return HistoryRepository(session)


def resolve_optional_repository(repo: object) -> HistoryRepository | object | None:
    """Allow direct in-process Python test calls while using FastAPI DI over HTTP."""
    if isinstance(repo, DependsParam):
        return None
    return repo  # type: ignore[return-value]


def map_db_exception(exc: Exception) -> NoReturn:
    """Translate database layer errors into safe HTTP responses without leaking internals."""
    if isinstance(exc, (InvalidIdentifierError, DatabaseValidationError)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    if isinstance(exc, RecordNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    if isinstance(exc, (DatabaseError, SQLAlchemyError)):
        detail = str(exc) if isinstance(exc, DatabaseError) else "Database operation failed."
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=detail,
        ) from exc
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Unexpected database error occurred.",
    ) from exc
