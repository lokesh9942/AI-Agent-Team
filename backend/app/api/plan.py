"""API route for generating a multi-agent workflow plan."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.agents import (
    AgentPlanningError,
    AgentRole,
    InvalidQuestionError,
    TeamManagerAgent,
)

router = APIRouter(tags=["Planning"])

_default_team_manager = TeamManagerAgent()


def get_team_manager() -> TeamManagerAgent:
    """Provide the TeamManagerAgent instance for FastAPI dependency injection."""
    return _default_team_manager


class PlanRequest(BaseModel):
    """Request body accepted by POST /plan."""

    question: str = Field(
        ...,
        description="Your research or study question for the AI Agent Team.",
        examples=["Explain how photosynthesis works in simple terms"],
    )


class WorkflowStepResponse(BaseModel):
    """One step in the planned agent workflow."""

    step_number: int
    agent: AgentRole
    task: str
    depends_on: list[int]


class PlanResponse(BaseModel):
    """Structured workflow plan returned by POST /plan."""

    question: str
    primary_agent: AgentRole
    intent: str
    reasoning: str
    mode: str
    workflow: list[WorkflowStepResponse]


@router.post(
    "/plan",
    response_model=PlanResponse,
    summary="Create a multi-agent research or study workflow plan",
    responses={
        400: {"description": "Question is empty, too short, or invalid."},
        500: {"description": "Unexpected error while planning the workflow."},
    },
)
def create_agent_plan(
    payload: PlanRequest,
    manager: TeamManagerAgent = Depends(get_team_manager),
) -> PlanResponse:
    """Analyze a question, pick the primary specialist agent, and return a 3-agent workflow."""
    try:
        team_plan = manager.create_plan(payload.question)
    except InvalidQuestionError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except AgentPlanningError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    return PlanResponse(
        question=team_plan.question,
        primary_agent=team_plan.primary_agent,
        intent=team_plan.intent,
        reasoning=team_plan.reasoning,
        mode=team_plan.mode,
        workflow=[
            WorkflowStepResponse(
                step_number=step.step_number,
                agent=step.agent,
                task=step.task,
                depends_on=step.depends_on,
            )
            for step in team_plan.workflow
        ],
    )
