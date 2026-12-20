"""FastAPI application entry point for AI Agent Team – Smart Research & Study Assistant."""

from fastapi import FastAPI

from app.api import plan_router, research_router, workflow_router

app = FastAPI(
    title="AI Agent Team – Smart Research & Study Assistant",
    description="Backend API for the multi-agent research and study assistant.",
    version="0.1.0",
)

app.include_router(plan_router)
app.include_router(research_router)
app.include_router(workflow_router)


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
