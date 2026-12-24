"""API route for generating a multi-agent workflow plan."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.agents import (
    AgentPlanningError,
    AgentRole,
    InvalidQuestionError,
    InvalidWorkflowTypeError,
    TaskType,
    TeamManagerAgent,
    WorkflowType,
)
from app.api.dependencies import get_current_user
from app.core import AuthenticatedUser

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
    workflow_type: WorkflowType | None = Field(
        default=None,
        description="Optional workflow mode override (auto-selected if omitted).",
        examples=[None],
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
    task_type: TaskType
    workflow_type: WorkflowType
    selected_agents: list[AgentRole]
    workflow: list[WorkflowStepResponse]


@router.post(
    "/plan",
    response_model=PlanResponse,
    summary="Create a dynamic multi-agent research or study workflow plan",
    responses={
        400: {"description": "Question or workflow_type is empty or invalid."},
        401: {"description": "Missing or invalid authentication token."},
        500: {"description": "Unexpected error while planning the workflow."},
        503: {"description": "Authentication service is unavailable."},
    },
)
def create_agent_plan(
    payload: PlanRequest,
    manager: TeamManagerAgent = Depends(get_team_manager),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> PlanResponse:
    """Classify a request, select only needed specialists, and return the workflow plan."""
    del current_user
    try:
        team_plan = manager.create_plan(
            payload.question,
            workflow_type=payload.workflow_type,
        )
    except (InvalidQuestionError, InvalidWorkflowTypeError) as exc:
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
        task_type=team_plan.task_type,
        workflow_type=team_plan.workflow_type,
        selected_agents=team_plan.selected_agents,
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
