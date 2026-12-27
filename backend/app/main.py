"""FastAPI application entry point for AI Agent Team – Smart Research & Study Assistant."""

import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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


def _configure_logging() -> None:
    """Ensure application diagnostic logs reach stdout on container platforms like Render."""
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(
            level=logging.INFO,
            stream=sys.stdout,
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )


_configure_logging()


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
