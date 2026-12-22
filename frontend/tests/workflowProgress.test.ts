import assert from "node:assert/strict";
import test from "node:test";
import type { PlanResponse, ResearchResponse, WorkflowResponse } from "../src/types/api.ts";
import {
  applyWorkflowStreamEvent,
  completeResearchProgressState,
  computeDashboardStats,
  createIdleProgressState,
  createResearchRunningState,
  createWorkflowRunningState,
  failResearchProgressState,
  fromPlanResponse,
  fromWorkflowResponse,
} from "../src/utils/workflowProgress.ts";

test("idle state puts all four agents in waiting without fake metrics", () => {
  const idle = createIdleProgressState();
  assert.equal(idle.runMode, "idle");
  assert.equal(idle.executionStatus, "idle");
  assert.equal(idle.percentComplete, 0);
  assert.equal(idle.agents.length, 4);
  assert.deepEqual(
    idle.agents.map((a) => [a.key, a.status]),
    [
      ["team_manager", "waiting"],
      ["research", "waiting"],
      ["writer", "waiting"],
      ["reviewer", "waiting"],
    ]
  );
});

test("direct research lifecycle transitions honestly from running to completed or failed", () => {
  const running = createResearchRunningState("How do Python generators work?");
  assert.equal(running.executionStatus, "running");
  assert.deepEqual(
    running.agents.map((a) => [a.key, a.status]),
    [
      ["team_manager", "skipped"],
      ["research", "running"],
      ["writer", "skipped"],
      ["reviewer", "skipped"],
    ]
  );

  const mockResponse: ResearchResponse = {
    question: "How do Python generators work?",
    title: "Python Generators Guide",
    request_summary: "Explains lazy iteration.",
    sections: [{ heading: "Yield", key_points: ["Pauses execution cleanly."] }],
    conclusion: "Saves memory.",
    mode: "gemini",
    model: "gemini-4-hydrogen",
    sources: [],
    knowledge_basis: "gemini_general_knowledge",
    web_search_used: false,
    sources_opened_verified: false,
    source_verification_note: "",
    research_id: "rep-1",
    saved_to_history: true,
    conversation_id: null,
  };

  const completed = completeResearchProgressState(running, mockResponse);
  assert.equal(completed.executionStatus, "completed");
  assert.equal(completed.percentComplete, 100);
  assert.equal(completed.agents[1].status, "completed");
  assert.match(completed.agents[1].executionResult ?? "", /Python Generators Guide/);

  const failed = failResearchProgressState(running, "GEMINI_API_KEY is not configured.");
  assert.equal(failed.executionStatus, "failed");
  assert.equal(failed.agents[1].status, "failed");
  assert.equal(failed.agents[1].errorMessage, "GEMINI_API_KEY is not configured.");
});

test("plan preview reflects dynamic selection for research_only vs full workflows", () => {
  const researchOnlyPlan: PlanResponse = {
    question: "Find facts about Mars",
    primary_agent: "research",
    intent: "research_and_study",
    reasoning: "Routed to Research Agent only.",
    mode: "rule_based",
    task_type: "fact_lookup",
    workflow_type: "research_only",
    selected_agents: ["research"],
    workflow: [
      {
        step_number: 1,
        agent: "research",
        task: "Gather key facts for: Find facts about Mars",
        depends_on: [],
      },
    ],
  };

  const tracker = fromPlanResponse(researchOnlyPlan);
  assert.equal(tracker.executionStatus, "planned");
  assert.equal(tracker.workflowType, "research_only");
  assert.deepEqual(
    tracker.agents.map((a) => [a.key, a.status, a.selectionLabel]),
    [
      ["team_manager", "completed", "Selected"],
      ["research", "waiting", "Selected (Ready)"],
      ["writer", "skipped", "Not Selected"],
      ["reviewer", "skipped", "Not Selected"],
    ]
  );
  assert.equal(tracker.agents[1].currentTask, "Gather key facts for: Find facts about Mars");
});

test("streaming stage events update active agent without simulating future stages", () => {
  let state = createWorkflowRunningState("Explain SQLite transactions", "research_and_writing");
  assert.equal(state.agents[0].status, "running");
  assert.equal(state.agents[1].status, "waiting");

  state = applyWorkflowStreamEvent(state, {
    type: "stage",
    stage: "team_manager",
    agent_name: "Team Manager Agent",
    status: "completed",
    selected: true,
    attempts: 1,
    detail: "Selected research and writer.",
    percent_complete: 33,
  });

  state = applyWorkflowStreamEvent(state, {
    type: "plan",
    workflow_type: "research_and_writing",
    task_type: "study_writing",
    selected_agents: ["research", "writer"],
    percent_complete: 33,
    team_plan: {
      question: "Explain SQLite transactions",
      primary_agent: "research",
      intent: "research_and_study",
      reasoning: "Selected research and writer.",
      mode: "rule_based",
      task_type: "study_writing",
      workflow_type: "research_and_writing",
      selected_agents: ["research", "writer"],
      workflow: [
        { step_number: 1, agent: "research", task: "Research SQLite ACID", depends_on: [] },
        { step_number: 2, agent: "writer", task: "Draft study notes", depends_on: [1] },
      ],
    },
    stages: [
      {
        stage: "team_manager",
        agent_name: "Team Manager Agent",
        status: "completed",
        selected: true,
        attempts: 1,
        detail: "Selected research and writer.",
      },
      {
        stage: "research",
        agent_name: "Research Agent",
        status: "pending",
        selected: true,
        attempts: 0,
        detail: "Research SQLite ACID",
      },
      {
        stage: "writer",
        agent_name: "Writer Agent",
        status: "pending",
        selected: true,
        attempts: 0,
        detail: "Draft study notes",
      },
      {
        stage: "reviewer",
        agent_name: "Reviewer Agent",
        status: "not_selected",
        selected: false,
        attempts: 0,
        detail: "Not needed for 'research_and_writing' workflow.",
      },
    ],
  });

  assert.equal(state.agents[3].status, "skipped");
  assert.equal(state.agents[3].selectionLabel, "Not Selected");

  state = applyWorkflowStreamEvent(state, {
    type: "stage",
    stage: "research",
    agent_name: "Research Agent",
    status: "running",
    selected: true,
    attempts: 1,
    detail: "Research SQLite ACID",
    percent_complete: 33,
  });
  assert.equal(state.agents[1].status, "running");
  assert.equal(state.agents[2].status, "waiting");

  const finalResponse: WorkflowResponse = {
    question: "Explain SQLite transactions",
    execution_status: "failed",
    workflow_type: "research_and_writing",
    task_type: "study_writing",
    selected_agents: ["research", "writer"],
    stages: [
      {
        stage: "team_manager",
        agent_name: "Team Manager Agent",
        status: "completed",
        selected: true,
        attempts: 1,
        detail: "Selected research and writer.",
      },
      {
        stage: "research",
        agent_name: "Research Agent",
        status: "failed",
        selected: true,
        attempts: 1,
        detail: "GEMINI_API_KEY is missing.",
      },
      {
        stage: "writer",
        agent_name: "Writer Agent",
        status: "skipped",
        selected: true,
        attempts: 0,
        detail: "",
      },
      {
        stage: "reviewer",
        agent_name: "Reviewer Agent",
        status: "not_selected",
        selected: false,
        attempts: 0,
        detail: "Not needed for 'research_and_writing' workflow.",
      },
    ],
    progress: {
      total_selected_agents: 3,
      completed_agents: 1,
      failed_agents: 1,
      skipped_agents: 1,
      not_selected_agents: 1,
      percent_complete: 33,
      current_stage: "research",
      events: ["[33%] team_manager: Selected research and writer.", "[33%] research: GEMINI_API_KEY is missing."],
    },
    research_report: null,
    study_notes: null,
    review_report: null,
    final_output: null,
    revisions_performed: 0,
    revision_triggered: false,
    recovery_actions: [],
    recovery_hint: "Add a valid GEMINI_API_KEY to .env and retry the workflow.",
    error: "GEMINI_API_KEY is missing.",
    error_stage: "research",
    error_code: "missing_api_key",
    research_id: null,
    saved_to_history: false,
    conversation_id: null,
  };

  const hydrated = fromWorkflowResponse(finalResponse);
  assert.equal(hydrated.executionStatus, "failed");
  assert.equal(hydrated.agents[1].status, "failed");
  assert.equal(hydrated.agents[1].errorMessage, "GEMINI_API_KEY is missing.");
  assert.equal(hydrated.agents[2].status, "skipped");
  assert.equal(hydrated.agents[2].selectionLabel, "Skipped");
  assert.equal(hydrated.agents[3].selectionLabel, "Not Selected");

  const partialFailure: WorkflowResponse = {
    ...finalResponse,
    execution_status: "partial_failure",
    workflow_type: "research_and_writing",
    error_stage: "writer",
    error_code: "writing_failed",
    error: "Writer failed to draft study notes.",
    stages: [
      finalResponse.stages[0],
      {
        stage: "research",
        agent_name: "Research Agent",
        status: "completed",
        selected: true,
        attempts: 1,
        detail: "Generated report",
      },
      {
        stage: "writer",
        agent_name: "Writer Agent",
        status: "failed",
        selected: true,
        attempts: 1,
        detail: "Writer failed to draft study notes.",
      },
      finalResponse.stages[3],
    ],
  };
  const partialHydrated = fromWorkflowResponse(partialFailure);
  assert.equal(partialHydrated.executionStatus, "partial_failure");
  assert.equal(partialHydrated.agents[1].status, "completed");
  assert.equal(partialHydrated.agents[2].status, "failed");
  assert.equal(partialHydrated.agents[3].status, "skipped");
});

test("computeDashboardStats reports exact totals without fabricated numbers", () => {
  const stats = computeDashboardStats({
    backendOnline: true,
    health: { status: "ok", service: "AI Agent Team Backend", version: "0.1.0" },
    conversationsTotal: 12,
    historyTotal: 5,
    historyItems: [
      {
        id: "r1",
        question: "Q1",
        title: "T1",
        request_summary: "S1",
        sections: [{ heading: "H1", key_points: ["P1"] }],
        conclusion: "C1",
        mode: "gemini",
        model: "gemini-4-hydrogen",
        sources: [],
        knowledge_basis: "web_search_and_gemini",
        web_search_used: true,
        sources_opened_verified: false,
        source_verification_note: "",
        created_at: "2026-12-22T10:00:00Z",
      },
      {
        id: "r2",
        question: "Q2",
        title: "T2",
        request_summary: "S2",
        sections: [{ heading: "H2", key_points: ["P2"] }],
        conclusion: "C2",
        mode: "gemini",
        model: "gemini-4-hydrogen",
        sources: [],
        knowledge_basis: "gemini_general_knowledge",
        web_search_used: false,
        sources_opened_verified: false,
        source_verification_note: "",
        created_at: "2026-12-22T09:00:00Z",
      },
    ],
  });

  assert.equal(stats.backendOnline, true);
  assert.equal(stats.serviceVersion, "0.1.0");
  assert.equal(stats.conversationsTotal, 12);
  assert.equal(stats.historyTotal, 5);
  assert.equal(stats.loadedReportsCount, 2);
  assert.equal(stats.webGroundedLoadedCount, 1);
});
