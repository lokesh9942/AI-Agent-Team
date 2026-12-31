"""FastAPI application entry point for AI Agent Team – Smart Research & Study Assistant."""

import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api import (
    conversations_router,
    health_router,
    history_router,
    plan_router,
    research_router,
    workflow_router,
)
from app.core import get_settings
from app.db import init_database


_QUIET_HTTP_CLIENT_LOGGERS: tuple[str, ...] = ("httpx", "httpx2")


def _configure_logging() -> None:
    """Ensure application diagnostic logs reach stdout on container platforms like Render."""
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(
            level=logging.INFO,
            stream=sys.stdout,
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )
    # Suppress HTTP client INFO request lines that print upstream hostnames (e.g., Upstash).
    for logger_name in _QUIET_HTTP_CLIENT_LOGGERS:
        logging.getLogger(logger_name).setLevel(logging.WARNING)


_configure_logging()

logger = logging.getLogger(__name__)
_INTERNAL_ERROR_DETAIL = "Internal server error."
_SAFE_ERROR_LOGGED_KEY = "_safe_error_logged"


def _safe_route_template(scope: Scope) -> str | None:
    """Return the matched route template only; omit raw paths to avoid logging IDs or secrets."""
    route = scope.get("route")
    template = getattr(route, "path", None)
    if not isinstance(template, str):
        return None
    cleaned = "".join(ch for ch in template if 32 <= ord(ch) < 127).strip()
    return cleaned or None


def _log_unhandled_exception(*, layer: str, scope: Scope, exc: BaseException) -> None:
    """Log unexpected errors once using an allowlist of non-sensitive fields only."""
    if scope.get(_SAFE_ERROR_LOGGED_KEY):
        return
    scope[_SAFE_ERROR_LOGGED_KEY] = True

    fields: dict[str, object] = {
        "event": "unhandled_exception",
        "layer": layer,
        "exception_type": type(exc).__name__,
        "http_status": 500,
    }
    raw_method = scope.get("method")
    if isinstance(raw_method, str) and raw_method.isalpha():
        fields["method"] = raw_method.upper()
    route_template = _safe_route_template(scope)
    if route_template is not None:
        fields["path"] = route_template
    logger.error("%s", " ".join(f"{key}={value}" for key, value in fields.items()))


class SafeErrorMiddleware:
    """Catch unhandled HTTP exceptions inside CORSMiddleware and return safe JSON 500 responses."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def wrapped_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, wrapped_send)
        except Exception as exc:
            if response_started:
                _log_unhandled_exception(layer="app_after_start", scope=scope, exc=exc)
                raise
            _log_unhandled_exception(layer="app", scope=scope, exc=exc)
            response = JSONResponse(
                status_code=500,
                content={"detail": _INTERNAL_ERROR_DETAIL},
            )
            await response(scope, receive, send)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Ensure SQLite database tables are initialized automatically on startup."""
    init_database()
    yield


app = FastAPI(
    title="AI Agent Team – Smart Research & Study Assistant",
    description="Backend API for the multi-agent research and study assistant.",
    version="0.1.0",
    lifespan=lifespan,
)

# Register SafeErrorMiddleware before CORSMiddleware so CORS wraps error responses (Starlette prepends).
app.add_middleware(SafeErrorMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(get_settings().cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
    expose_headers=[
        "Retry-After",
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
    ],
)


@app.exception_handler(Exception)
async def outer_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Last-resort JSON 500 fallback only for errors escaping inner SafeErrorMiddleware."""
    _log_unhandled_exception(layer="outer", scope=request.scope, exc=exc)
    return JSONResponse(status_code=500, content={"detail": _INTERNAL_ERROR_DETAIL})

app.include_router(health_router)
app.include_router(plan_router)
app.include_router(research_router)
app.include_router(workflow_router)
app.include_router(history_router)
app.include_router(conversations_router)


@app.get("/", tags=["General"])
def read_root() -> dict[str, str]:
    """Return a welcome message and useful starter links."""
    return {
        "message": "Welcome to AI Agent Team – Smart Research & Study Assistant API",
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health", tags=["Health"])
def health_check() -> dict[str, str]:
    """Simple health-check endpoint to verify the backend server is running."""
    return {
        "status": "ok",
        "service": "AI Agent Team Backend",
        "version": "0.1.0",
    }
