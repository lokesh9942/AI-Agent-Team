/** Exact TypeScript contracts matching the FastAPI backend Pydantic schemas. */

export type MessageRole = "user" | "assistant" | "system";

export type ExecutionMode = "research" | "workflow";

export type WorkflowTypeOption =
  | "research_only"
  | "research_and_writing"
  | "research_writing_review"
  | "full_multi_agent";

export type WebSearchToggle = "auto" | "on" | "off";

export type StageStatusValue =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "skipped"
  | "not_selected";

export interface WorkflowStepResponse {
  step_number: number;
  agent: string;
  task: string;
  depends_on: number[];
}

export interface PlanRequestPayload {
  question: string;
  workflow_type?: WorkflowTypeOption | null;
}

export interface PlanResponse {
  question: string;
  primary_agent: string;
  intent: string;
  reasoning: string;
  mode: string;
  task_type: string;
  workflow_type: string;
  selected_agents: string[];
  workflow: WorkflowStepResponse[];
}

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
}

export interface RedisHealthResponse {
  status: string;
  redis: string;
}

export interface ResearchSection {
  heading: string;
  key_points: string[];
}

export interface ResearchSource {
  title: string;
  url: string;
  description: string;
  provider: string;
}

export interface ResearchRequestPayload {
  question: string;
  context?: string;
  use_web_search?: boolean | null;
  max_search_results?: number | null;
  save_to_history?: boolean;
  conversation_id?: string | null;
}

export interface ResearchResponse {
  question: string;
  title: string;
  request_summary: string;
  sections: ResearchSection[];
  conclusion: string;
  mode: string;
  model: string;
  sources: ResearchSource[];
  knowledge_basis: string;
  web_search_used: boolean;
  sources_opened_verified: boolean;
  source_verification_note: string;
  research_id: string | null;
  saved_to_history: boolean;
  conversation_id: string | null;
}

export interface WorkflowStage {
  stage: string;
  agent_name: string;
  status: string;
  selected: boolean;
  attempts: number;
  detail: string;
}

export interface WorkflowProgress {
  total_selected_agents: number;
  completed_agents: number;
  failed_agents: number;
  skipped_agents: number;
  not_selected_agents: number;
  percent_complete: number;
  current_stage: string;
  events: string[];
}

export interface StudySection {
  heading: string;
  summary: string;
  key_points: string[];
  detailed_explanation: string;
}

export interface StudyNotes {
  question: string;
  title: string;
  style: string;
  overview: string;
  sections: StudySection[];
  takeaways: string[];
  conclusion: string;
  markdown: string;
  mode: string;
}

export interface ReviewIssue {
  category: string;
  severity: string;
  message: string;
  location: string;
}

export interface ReviewSuggestion {
  category: string;
  action: string;
  priority: string;
}

export interface ReviewReport {
  target_type: string;
  title: string;
  question: string;
  quality_score: number;
  category_scores: Record<string, number>;
  strengths: string[];
  weaknesses: string[];
  issues?: ReviewIssue[];
  suggestions?: ReviewSuggestion[];
  factual_accuracy_verified: boolean;
  verification_disclaimer: string;
  mode: string;
}

export interface WorkflowFinalOutput {
  title: string;
  markdown: string;
  quality_score: number | null;
  factual_accuracy_verified: boolean;
  verification_disclaimer: string;
  ready_for_study: boolean;
}

export interface WorkflowRequestPayload {
  question: string;
  workflow_type?: WorkflowTypeOption | null;
  writing_style?: string | null;
  auto_revise?: boolean;
  max_revisions?: number;
  min_quality_score?: number;
  recover_on_error?: boolean;
  use_web_search?: boolean | null;
  save_to_history?: boolean;
  conversation_id?: string | null;
}

export interface WorkflowResponse {
  question: string;
  execution_status: string;
  workflow_type: WorkflowTypeOption | string;
  task_type: string;
  selected_agents: string[];
  stages: WorkflowStage[];
  progress: WorkflowProgress | null;
  team_plan?: PlanResponse | null;
  research_report: ResearchResponse | null;
  study_notes: StudyNotes | null;
  review_report: ReviewReport | null;
  final_output: WorkflowFinalOutput | null;
  revisions_performed: number;
  revision_triggered: boolean;
  recovery_actions: string[];
  recovery_hint: string | null;
  error: string | null;
  error_stage: string | null;
  error_code: string | null;
  research_id: string | null;
  saved_to_history: boolean;
  conversation_id: string | null;
}

export interface WorkflowStreamStageEvent {
  type: "stage";
  stage: string;
  agent_name: string;
  status: StageStatusValue;
  selected: boolean;
  attempts: number;
  detail: string;
  percent_complete: number;
}

export interface WorkflowStreamPlanEvent {
  type: "plan";
  workflow_type: string;
  task_type: string;
  selected_agents: string[];
  team_plan: PlanResponse;
  stages: WorkflowStage[];
  percent_complete: number;
}

export interface WorkflowStreamResultEvent {
  type: "result";
  payload: WorkflowResponse;
}

export interface WorkflowStreamErrorEvent {
  type: "error";
  status_code: number;
  detail: string;
}

export type WorkflowStreamEvent =
  | WorkflowStreamStageEvent
  | WorkflowStreamPlanEvent
  | WorkflowStreamResultEvent
  | WorkflowStreamErrorEvent;

export interface ResearchHistoryItem {
  id: string;
  question: string;
  title: string;
  request_summary: string;
  sections: ResearchSection[];
  conclusion: string;
  mode: string;
  model: string;
  sources: ResearchSource[];
  knowledge_basis: string;
  web_search_used: boolean;
  sources_opened_verified: boolean;
  source_verification_note: string;
  created_at: string;
}

export interface ResearchHistoryListResponse {
  items: ResearchHistoryItem[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface DeleteHistoryResponse {
  deleted: boolean;
  id: string;
  message: string;
}

export interface ConversationSummary {
  id: string;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationListResponse {
  items: ConversationSummary[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface ConversationMessage {
  id: string;
  conversation_id: string;
  sequence: number;
  role: MessageRole;
  content: string;
  research_id: string | null;
  workflow?: WorkflowResponse | null;
  created_at: string;
}

export interface ConversationDetailResponse {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  messages: ConversationMessage[];
}

export interface ConversationMessagesResponse {
  conversation_id: string;
  total: number;
  messages: ConversationMessage[];
}

export interface DeleteConversationResponse {
  deleted: boolean;
  id: string;
  message: string;
}
