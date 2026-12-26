"""Authenticated Redis connectivity diagnostic endpoint."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.api.dependencies import get_current_user
from app.core import AuthenticatedUser, Settings, get_settings
from app.core.rate_limit import _build_redis_client

router = APIRouter(tags=["Health"])


class RedisHealthResponse(BaseModel):
    """Response payload returned when Upstash Redis responds to PING."""

    status: str = "ok"
    redis: str = "reachable"


@router.get(
    "/health/redis",
    response_model=RedisHealthResponse,
    summary="Check Upstash Redis connectivity with an authenticated PING",
    responses={
        401: {"description": "Missing or invalid authentication token."},
        503: {"description": "Authentication service or Redis is unavailable or not configured."},
    },
)
def redis_health_check(
    current_user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> RedisHealthResponse:
    """Run a read-only Upstash Redis PING in FastAPI's threadpool using the 5s client timeout."""
    del current_user
    if (
        not settings.has_upstash_config
        or not settings.upstash_redis_rest_url
        or not settings.upstash_redis_rest_token
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Redis service is not configured.",
        )

    client = None
    try:
        client = _build_redis_client(
            settings.upstash_redis_rest_url,
            settings.upstash_redis_rest_token,
        )
        pong = client.ping()
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Redis service is unavailable.",
        ) from None
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass

    if not isinstance(pong, str) or pong.strip().upper() != "PONG":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Redis service is unavailable.",
        )

    return RedisHealthResponse(status="ok", redis="reachable")
