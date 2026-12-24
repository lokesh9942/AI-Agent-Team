"""Shared FastAPI dependencies for auth, rate limiting, and safe DB errors (Day 10–14)."""

from __future__ import annotations

from typing import NoReturn

from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.params import Depends as DependsParam
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core import (
    AuthenticatedUser,
    AuthenticationError,
    ClerkJWTVerifier,
    RateLimitDecision,
    UpstashRateLimitService,
    extract_client_ip,
)
from app.db import (
    DatabaseError,
    DatabaseValidationError,
    HistoryRepository,
    InvalidIdentifierError,
    RecordNotFoundError,
    get_db_session,
)

_bearer_scheme = HTTPBearer(auto_error=False)
_default_jwt_verifier = ClerkJWTVerifier()
_default_rate_limiter = UpstashRateLimitService()


def get_jwt_verifier() -> ClerkJWTVerifier:
    """Provide ClerkJWTVerifier configured from active settings."""
    return _default_jwt_verifier


def get_rate_limit_service() -> UpstashRateLimitService:
    """Provide UpstashRateLimitService configured from active settings."""
    return _default_rate_limiter


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    verifier: ClerkJWTVerifier = Depends(get_jwt_verifier),
) -> AuthenticatedUser:
    """Verify Clerk Bearer JWT from Authorization header and return the authenticated user."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Provide a Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return verifier.verify_token(credentials.credentials)
    except AuthenticationError as exc:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
            headers=headers,
        ) from exc


def enforce_ai_rate_limit(
    request: Request,
    response: Response,
    current_user: AuthenticatedUser = Depends(get_current_user),
    rate_limiter: UpstashRateLimitService = Depends(get_rate_limit_service),
) -> RateLimitDecision:
    """Enforce per-user (minute + day) and IP-burst limits via Upstash Redis."""
    settings = rate_limiter._effective_settings()
    client_ip = extract_client_ip(request, settings)
    decision = rate_limiter.check_ai_limit(user_id=current_user.user_id, client_ip=client_ip)
    for header_name, header_value in decision.response_headers().items():
        response.headers[header_name] = header_value
    return decision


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
