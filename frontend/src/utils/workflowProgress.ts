import type {
  ExecutionMode,
  HealthResponse,
  PlanResponse,
  ResearchHistoryItem,
  ResearchResponse,
  WorkflowResponse,
  WorkflowStage,
  WorkflowStreamEvent,
  WorkflowTypeOption,
} from "../types/api";

export type AgentKey = "team_manager" | "research" | "writer" | "reviewer";

export type AgentUiStatus = "waiting" | "running" | "completed" | "skipped" | "failed";

export interface AgentCardViewModel {
  key: AgentKey;
  name: string;
  roleSummary: string;
  status: AgentUiStatus;
  selected: boolean;
  selectionLabel: string;
  currentTask: string;
  executionResult: string | null;
  errorMessage: string | null;
  attempts: number;
}

export interface ProgressTrackerState {
  runMode: "idle" | "research" | "workflow" | "plan";
  question: string | null;
  executionStatus: string;
  workflowType: string | null;
  taskType: string | null;
  percentComplete: number;
  currentStage: string | null;
  revisionsPerformed: number;
  revisionTriggered: boolean;
  agents: AgentCardViewModel[];
  events: string[];
  recoveryActions: string[];
  recoveryHint: string | null;
  error: string | null;
  errorStage: string | null;
  errorCode: string | null;
  teamPlanReasoning: string | null;
}

export interface WorkflowModeDescriptor {
  id: "direct_research" | "auto" | WorkflowTypeOption;
  label: string;
  executionMode: ExecutionMode;
  workflowType: WorkflowTypeOption | null;
  pipelineLabel: string;
  description: string;
}

export interface DashboardStats {
  backendOnline: boolean | null;
  serviceName: string;
  serviceVersion: string | null;
  conversationsTotal: number | null;
  historyTotal: number | null;
  loadedReportsCount: number;
  webGroundedLoadedCount: number;
}

interface AgentMeta {
  key: AgentKey;
  name: string;
  roleSummary: string;
  idleTask: string;
}

export const AGENT_ORDER: readonly AgentMeta[] = [
  {
    key: "team_manager",
    name: "Team Manager Agent",
    roleSummary: "Classifies task type & routes only required specialists",
    idleTask: "Waiting to analyze request and build workflow plan",
  },
  {
    key: "research",
    name: "Research Agent",
    roleSummary: "Retrieves web snippets (when enabled) & drafts structured report",
    idleTask: "Waiting for research assignment",
  },
  {
    key: "writer",
    name: "Writer Agent",
    roleSummary: "Transforms ResearchReport into Markdown study notes",
    idleTask: "Waiting to draft structured study notes",
  },
  {
    key: "reviewer",
    name: "Reviewer Agent",
    roleSummary: "Evaluates clarity, completeness, relevance & structure (0–100)",
    idleTask: "Waiting to review generated study material",
  },
];

export const WORKFLOW_MODE_CATALOG: readonly WorkflowModeDescriptor[] = [
  {
    id: "direct_research",
    label: "Direct Research Report",
    executionMode: "research",
    workflowType: null,
    pipelineLabel: "Research Agent only (POST /research)",
    description: "Fast single-agent research report with optional Tavily web citations.",
  },
  {
    id: "auto",
    label: "Auto Team Workflow",
    executionMode: "workflow",
    workflowType: null,
    pipelineLabel: "Team Manager picks minimal needed agents",
    description: "Automatically classifies fact lookup, writing, review, or full study scope.",
  },
  {
    id: "research_only",
    label: "Research Only Workflow",
    executionMode: "workflow",
    workflowType: "research_only",
    pipelineLabel: "Team Manager -> Research (Skips Writer & Reviewer)",
    description: "Fact-lookup workflow that skips study notes and quality review stages.",
  },
  {
    id: "research_and_writing",
    label: "Research + Writing",
    executionMode: "workflow",
    workflowType: "research_and_writing",
    pipelineLabel: "Team Manager -> Research -> Writer (Skips Reviewer)",
    description: "Produces both a structured research report and Markdown study notes.",
  },
  {
    id: "research_writing_review",
    label: "Single-Pass Review",
    executionMode: "workflow",
    workflowType: "research_writing_review",
    pipelineLabel: "Team Manager -> Research -> Writer -> Reviewer",
    description: "Runs all 4 agents once without automatic note revision retries.",
  },
  {
    id: "full_multi_agent",
    label: "Full Multi-Agent Team",
    executionMode: "workflow",
    workflowType: "full_multi_agent",
    pipelineLabel: "All 4 Agents + Bounded Auto-Revision Loop",
    description: "Runs full collaboration and triggers bounded revision if review flags issues.",
  },
];

export function formatSnakeLabel(raw: string | null | undefined): string {
  if (!raw) return "";
  return raw.replaceAll("_", " ").replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function mapBackendStageStatus(rawStatus: string, selected: boolean): AgentUiStatus {
  if (!selected || rawStatus === "not_selected" || rawStatus === "skipped") {
    return "skipped";
  }
  if (rawStatus === "running") return "running";
  if (rawStatus === "completed") return "completed";
  if (rawStatus === "failed") return "failed";
  return "waiting";
}

function getAgentMeta(key: AgentKey): AgentMeta {
  return AGENT_ORDER.find((item) => item.key === key) ?? AGENT_ORDER[0];
}

function getTaskMapFromPlan(plan: PlanResponse | null | undefined): Partial<Record<AgentKey, string>> {
  const tasks: Partial<Record<AgentKey, string>> = {};
  if (!plan) return tasks;
  tasks.team_manager = `Classified '${formatSnakeLabel(plan.task_type)}' -> '${formatSnakeLabel(plan.workflow_type)}'`;
  for (const step of plan.workflow) {
    if (step.agent === "research" || step.agent === "writer" || step.agent === "reviewer") {
      tasks[step.agent] = step.task;
    }
  }
  return tasks;
}

function buildWorkflowStageResultSummary(
  key: AgentKey,
  wf: WorkflowResponse,
  stage: WorkflowStage
): string | null {
  if (stage.status === "failed") return null;
  if (key === "research" && wf.research_report) {
    const srcText =
      wf.research_report.sources.length > 0
        ? `, ${wf.research_report.sources.length} sources`
        : "";
    return `${wf.research_report.title} (${wf.research_report.sections.length} sections${srcText})`;
  }
  if (key === "writer" && wf.study_notes) {
    const revNote = wf.revisions_performed > 0 ? `, revisions: ${wf.revisions_performed}` : "";
    return `Generated ${wf.study_notes.style} study notes (${wf.study_notes.sections.length} sections${revNote})`;
  }
  if (key === "reviewer" && wf.review_report) {
    const verifiedLabel = wf.review_report.factual_accuracy_verified
      ? "sources verified"
      : "structural review only";
    return `Quality score: ${wf.review_report.quality_score}/100 (${verifiedLabel})`;
  }
  return stage.detail || null;
}

export function createIdleProgressState(): ProgressTrackerState {
  return {
    runMode: "idle",
    question: null,
    executionStatus: "idle",
    workflowType: null,
    taskType: null,
    percentComplete: 0,
    currentStage: null,
    revisionsPerformed: 0,
    revisionTriggered: false,
    agents: AGENT_ORDER.map((meta) => ({
      key: meta.key,
      name: meta.name,
      roleSummary: meta.roleSummary,
      status: "waiting",
      selected: false,
      selectionLabel: "Standby",
      currentTask: meta.idleTask,
      executionResult: null,
      errorMessage: null,
      attempts: 0,
    })),
    events: [],
    recoveryActions: [],
    recoveryHint: null,
    error: null,
    errorStage: null,
    errorCode: null,
    teamPlanReasoning: null,
  };
}

export function createResearchRunningState(question: string): ProgressTrackerState {
  return {
    runMode: "research",
    question,
    executionStatus: "running",
    workflowType: "direct_research",
    taskType: "research_report",
    percentComplete: 0,
    currentStage: "research",
    revisionsPerformed: 0,
    revisionTriggered: false,
    agents: AGENT_ORDER.map((meta) => {
      if (meta.key === "research") {
        return {
          key: meta.key,
          name: meta.name,
          roleSummary: meta.roleSummary,
          status: "running",
          selected: true,
          selectionLabel: "Selected",
          currentTask: question,
          executionResult: "Waiting for FastAPI Research Agent response...",
          errorMessage: null,
          attempts: 1,
        };
      }
      return {
        key: meta.key,
        name: meta.name,
        roleSummary: meta.roleSummary,
        status: "skipped",
        selected: false,
        selectionLabel: "Not Selected",
        currentTask: "Skipped in Direct Research mode (POST /research)",
        executionResult: null,
        errorMessage: null,
        attempts: 0,
      };
    }),
    events: [`Running Direct Research Agent for: ${question}`],
    recoveryActions: [],
    recoveryHint: null,
    error: null,
    errorStage: null,
    errorCode: null,
    teamPlanReasoning: null,
  };
}

export function completeResearchProgressState(
  prev: ProgressTrackerState,
  response: ResearchResponse
): ProgressTrackerState {
  const sourceLabel = response.web_search_used
    ? `${response.sources.length} web sources retrieved`
    : "Gemini general knowledge";
  return {
    ...prev,
    executionStatus: "completed",
    percentComplete: 100,
    currentStage: "research",
    error: null,
    errorStage: null,
    errorCode: null,
    events: [
      ...prev.events,
      `[100%] research: Generated "${response.title}" (${response.sections.length} sections, ${sourceLabel}).`,
    ],
    agents: prev.agents.map((agent) =>
      agent.key === "research"
        ? {
            ...agent,
            status: "completed",
            executionResult: `"${response.title}" (${response.sections.length} sections · ${sourceLabel} · model: ${response.model})`,
            errorMessage: null,
          }
        : agent
    ),
  };
}

export function failResearchProgressState(
  prev: ProgressTrackerState,
  errorMessage: string
): ProgressTrackerState {
  return {
    ...prev,
    executionStatus: "failed",
    percentComplete: 0,
    currentStage: "research",
    error: errorMessage,
    errorStage: "research",
    errorCode: null,
    events: [...prev.events, `[Error] research: ${errorMessage}`],
    agents: prev.agents.map((agent) =>
      agent.key === "research"
        ? {
            ...agent,
            status: "failed",
            executionResult: null,
            errorMessage,
          }
        : agent
    ),
  };
}

export function createWorkflowRunningState(
  question: string,
  requestedWorkflowType?: WorkflowTypeOption | null
): ProgressTrackerState {
  return {
    runMode: "workflow",
    question,
    executionStatus: "running",
    workflowType: requestedWorkflowType ?? null,
    taskType: null,
    percentComplete: 0,
    currentStage: "team_manager",
    revisionsPerformed: 0,
    revisionTriggered: false,
    agents: AGENT_ORDER.map((meta) => {
      if (meta.key === "team_manager") {
        return {
          key: meta.key,
          name: meta.name,
          roleSummary: meta.roleSummary,
          status: "running",
          selected: true,
          selectionLabel: "Selected",
          currentTask: "Classify request and select required specialist workflow",
          executionResult: "Analyzing user question on backend...",
          errorMessage: null,
          attempts: 1,
        };
      }
      return {
        key: meta.key,
        name: meta.name,
        roleSummary: meta.roleSummary,
        status: "waiting",
        selected: true,
        selectionLabel: "Pending Plan",
        currentTask: "Waiting for Team Manager routing plan...",
        executionResult: null,
        errorMessage: null,
        attempts: 0,
      };
    }),
    events: [`[0%] team_manager: Submitted question to backend workflow.`],
    recoveryActions: [],
    recoveryHint: null,
    error: null,
    errorStage: null,
    errorCode: null,
    teamPlanReasoning: null,
  };
}

export function fromPlanResponse(plan: PlanResponse): ProgressTrackerState {
  const taskMap = getTaskMapFromPlan(plan);
  const selectedSet = new Set(plan.selected_agents);
  const totalSelected = 1 + plan.selected_agents.length;
  const pct = totalSelected > 0 ? Math.round((1 / totalSelected) * 100) : 25;

  return {
    runMode: "plan",
    question: plan.question,
    executionStatus: "planned",
    workflowType: plan.workflow_type,
    taskType: plan.task_type,
    percentComplete: pct,
    currentStage: "team_manager",
    revisionsPerformed: 0,
    revisionTriggered: false,
    teamPlanReasoning: plan.reasoning,
    agents: AGENT_ORDER.map((meta) => {
      if (meta.key === "team_manager") {
        return {
          key: meta.key,
          name: meta.name,
          roleSummary: meta.roleSummary,
          status: "completed",
          selected: true,
          selectionLabel: "Selected",
          currentTask: taskMap.team_manager ?? meta.idleTask,
          executionResult: plan.reasoning,
          errorMessage: null,
          attempts: 1,
        };
      }
      const isSelected = selectedSet.has(meta.key);
      return {
        key: meta.key,
        name: meta.name,
        roleSummary: meta.roleSummary,
        status: isSelected ? "waiting" : "skipped",
        selected: isSelected,
        selectionLabel: isSelected ? "Selected (Ready)" : "Not Selected",
        currentTask: isSelected
          ? taskMap[meta.key] ?? meta.idleTask
          : `Not needed for '${formatSnakeLabel(plan.workflow_type)}' workflow.`,
        executionResult: isSelected
          ? "Planned by Team Manager. Run Full Team Workflow to execute."
          : null,
        errorMessage: null,
        attempts: 0,
      };
    }),
    events: [
      `[${pct}%] team_manager: Planned '${plan.workflow_type}' (${plan.selected_agents.join(" -> ")}).`,
    ],
    recoveryActions: [],
    recoveryHint: null,
    error: null,
    errorStage: null,
    errorCode: null,
  };
}

export function fromWorkflowResponse(wf: WorkflowResponse): ProgressTrackerState {
  const taskMap = getTaskMapFromPlan(wf.team_plan);
  const stageMap = new Map(wf.stages.map((s) => [s.stage, s]));

  const agents: AgentCardViewModel[] = AGENT_ORDER.map((meta) => {
    const stage = stageMap.get(meta.key);
    if (!stage) {
      return {
        key: meta.key,
        name: meta.name,
        roleSummary: meta.roleSummary,
        status: "waiting",
        selected: false,
        selectionLabel: "Standby",
        currentTask: meta.idleTask,
        executionResult: null,
        errorMessage: null,
        attempts: 0,
      };
    }

    const uiStatus = mapBackendStageStatus(stage.status, stage.selected);
    const selectionLabel = !stage.selected
      ? "Not Selected"
      : stage.status === "skipped"
        ? "Skipped"
        : "Selected";
    const assignedTask =
      taskMap[meta.key] ??
      (stage.selected ? meta.idleTask : `Not needed for '${formatSnakeLabel(wf.workflow_type)}' workflow.`);
    const errorMessage =
      stage.status === "failed" ? stage.detail || wf.error || "Stage failed." : null;
    const executionResult =
      uiStatus === "skipped"
        ? stage.detail || `Skipped (${selectionLabel})`
        : buildWorkflowStageResultSummary(meta.key, wf, stage);

    return {
      key: meta.key,
      name: stage.agent_name || meta.name,
      roleSummary: meta.roleSummary,
      status: uiStatus,
      selected: stage.selected,
      selectionLabel,
      currentTask: assignedTask,
      executionResult,
      errorMessage,
      attempts: stage.attempts,
    };
  });

  return {
    runMode: "workflow",
    question: wf.question,
    executionStatus: wf.execution_status,
    workflowType: wf.workflow_type,
    taskType: wf.task_type,
    percentComplete: wf.progress?.percent_complete ?? (wf.execution_status === "completed" ? 100 : 0),
    currentStage: wf.progress?.current_stage ?? wf.error_stage ?? null,
    revisionsPerformed: wf.revisions_performed,
    revisionTriggered: wf.revision_triggered,
    agents,
    events: wf.progress?.events ?? [],
    recoveryActions: wf.recovery_actions ?? [],
    recoveryHint: wf.recovery_hint ?? null,
    error: wf.error,
    errorStage: wf.error_stage,
    errorCode: wf.error_code,
    teamPlanReasoning: wf.team_plan?.reasoning ?? null,
  };
}

export function applyWorkflowStreamEvent(
  prev: ProgressTrackerState,
  event: WorkflowStreamEvent
): ProgressTrackerState {
  if (event.type === "result") {
    return fromWorkflowResponse(event.payload);
  }
  if (event.type === "error") {
    return {
      ...prev,
      executionStatus: "failed",
      error: event.detail,
      events: [...prev.events, `[Error] ${event.detail}`],
    };
  }
  if (event.type === "plan") {
    const taskMap = getTaskMapFromPlan(event.team_plan);
    const stageMap = new Map(event.stages.map((s) => [s.stage, s]));
    return {
      ...prev,
      workflowType: event.workflow_type,
      taskType: event.task_type,
      percentComplete: event.percent_complete,
      teamPlanReasoning: event.team_plan.reasoning,
      agents: prev.agents.map((agent) => {
        const stage = stageMap.get(agent.key);
        if (!stage) return agent;
        const uiStatus = mapBackendStageStatus(stage.status, stage.selected);
        return {
          ...agent,
          status: uiStatus,
          selected: stage.selected,
          selectionLabel: stage.selected ? "Selected" : "Not Selected",
          currentTask:
            taskMap[agent.key] ??
            (stage.selected ? agent.currentTask : stage.detail || "Not needed for this workflow."),
          executionResult:
            stage.status === "completed"
              ? stage.detail
              : !stage.selected
                ? stage.detail
                : null,
          attempts: stage.attempts,
        };
      }),
    };
  }

  // Stage event ("running" | "completed" | "failed" | "skipped")
  const targetKey = event.stage as AgentKey;
  const meta = getAgentMeta(targetKey);
  const nextStatus = mapBackendStageStatus(event.status, event.selected);
  const eventLine = `[${event.percent_complete}%] ${event.stage} (${event.status}): ${event.detail}`;
  const isFailure = nextStatus === "failed";

  return {
    ...prev,
    executionStatus: isFailure ? prev.executionStatus : "running",
    percentComplete: event.percent_complete,
    currentStage: event.stage,
    error: isFailure ? event.detail : prev.error,
    errorStage: isFailure ? event.stage : prev.errorStage,
    events: [...prev.events, eventLine],
    agents: prev.agents.map((agent) => {
      if (agent.key !== meta.key) return agent;
      return {
        ...agent,
        status: nextStatus,
        selected: event.selected,
        selectionLabel: event.selected ? "Selected" : "Not Selected",
        currentTask:
          nextStatus === "running" && event.detail
            ? event.detail
            : agent.currentTask,
        executionResult:
          nextStatus === "failed"
            ? null
            : event.detail || agent.executionResult,
        errorMessage: isFailure ? event.detail : null,
        attempts: Math.max(agent.attempts, event.attempts),
      };
    }),
  };
}

export function computeDashboardStats(params: {
  backendOnline: boolean | null;
  health: HealthResponse | null;
  conversationsTotal: number | null;
  historyTotal: number | null;
  historyItems: ResearchHistoryItem[];
}): DashboardStats {
  return {
    backendOnline: params.backendOnline,
    serviceName: params.health?.service ?? "AI Agent Team Backend",
    serviceVersion: params.health?.version ?? null,
    conversationsTotal: params.conversationsTotal,
    historyTotal: params.historyTotal,
    loadedReportsCount: params.historyItems.length,
    webGroundedLoadedCount: params.historyItems.filter((item) => item.web_search_used).length,
  };
}
