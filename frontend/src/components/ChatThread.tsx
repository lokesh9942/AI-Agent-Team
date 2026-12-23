import {
  AlertTriangle,
  BookOpenCheck,
  Bot,
  Compass,
  Loader2,
  Sparkles,
  User,
  X,
} from "lucide-react";
import type {
  ConversationMessage,
  ExecutionMode,
  PlanResponse,
  ResearchHistoryItem,
  ResearchResponse,
  WorkflowResponse,
} from "../types/api";
import { formatSnakeLabel, type ProgressTrackerState } from "../utils/workflowProgress";
import { AgentStatusCards } from "./AgentStatusCards";
import { ResearchReportCard } from "./ResearchReportCard";
import { WorkflowPipeline } from "./WorkflowPipeline";

export interface ThreadTurn {
  id: string;
  userQuestion: string;
  report: ResearchResponse | ResearchHistoryItem | null;
  workflow?: WorkflowResponse | null;
  assistantText?: string;
}

interface ChatThreadProps {
  activeConversationTitle: string | null;
  activeMessages: ConversationMessage[] | null;
  sessionTurns: ThreadTurn[];
  selectedHistoryReport: ResearchHistoryItem | null;
  linkedReportsById: Record<string, ResearchHistoryItem>;
  workflowsByMessageId: Record<string, WorkflowResponse>;
  workflowsByResearchId: Record<string, WorkflowResponse>;
  progressTracker: ProgressTrackerState;
  planPreview: PlanResponse | null;
  isLoadingThread: boolean;
  isSubmitting: boolean;
  activeMode: ExecutionMode;
  errorMessage: string | null;
  onDismissError: () => void;
  onSelectStarterPrompt: (prompt: string) => void;
}

const STARTER_PROMPTS = [
  "How does photosynthesis convert sunlight into chemical energy?",
  "How do Python generators save memory compared to lists?",
  "Explain how SQLite handles transactions and foreign keys",
];

export function ChatThread({
  activeConversationTitle,
  activeMessages,
  sessionTurns,
  selectedHistoryReport,
  linkedReportsById,
  workflowsByMessageId,
  workflowsByResearchId,
  progressTracker,
  planPreview,
  isLoadingThread,
  isSubmitting,
  activeMode,
  errorMessage,
  onDismissError,
  onSelectStarterPrompt,
}: ChatThreadProps) {
  const showProgressSection = progressTracker.runMode !== "idle";
  const showEmptyWorkspace =
    !isLoadingThread &&
    !selectedHistoryReport &&
    !planPreview &&
    !showProgressSection &&
    sessionTurns.length === 0 &&
    (!activeMessages || activeMessages.length === 0);

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-5 px-4 py-6 sm:px-6">
      {/* Error Alert */}
      {errorMessage && (
        <div
          role="alert"
          className="animate-fade-slide-up flex items-start justify-between gap-3 rounded-2xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-100"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <div>
              <p className="font-medium text-rose-200">Request Error</p>
              <p className="mt-0.5 text-xs leading-relaxed text-rose-200/90">{errorMessage}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onDismissError}
            aria-label="Dismiss error"
            className="rounded-lg p-1 text-rose-300 hover:bg-rose-900/50 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Live Workflow Progress & Agent Cards */}
      {showProgressSection && (
        <div className="space-y-3">
          <WorkflowPipeline tracker={progressTracker} />
          <AgentStatusCards
            agents={progressTracker.agents}
            recoveryHint={progressTracker.recoveryHint}
            errorStage={progressTracker.errorStage}
            errorCode={progressTracker.errorCode}
          />
        </div>
      )}

      {/* Team Manager Plan Preview (from POST /plan) */}
      {planPreview && (
        <section className="rounded-2xl border border-indigo-500/30 bg-slate-900/80 p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <Compass className="h-4 w-4 text-indigo-400" />
              <span>Team Manager Plan Preview</span>
            </h3>
            <div className="flex flex-wrap gap-1.5 text-[11px]">
              <span className="rounded-full border border-indigo-500/30 bg-indigo-500/15 px-2.5 py-0.5 text-indigo-300">
                Primary: {formatSnakeLabel(planPreview.primary_agent)}
              </span>
              <span className="rounded-full border border-slate-700 bg-slate-800 px-2.5 py-0.5 text-slate-300">
                {formatSnakeLabel(planPreview.workflow_type)}
              </span>
            </div>
          </div>

          <p className="mt-2 text-xs leading-relaxed text-slate-300">{planPreview.reasoning}</p>

          <ol className="mt-3 space-y-2">
            {planPreview.workflow.map((step) => (
              <li
                key={step.step_number}
                className="flex items-start gap-2.5 rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs"
              >
                <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-indigo-500/20 font-mono text-[11px] font-semibold text-indigo-300">
                  {step.step_number}
                </span>
                <div>
                  <p className="font-semibold capitalize text-slate-200">{step.agent} Agent</p>
                  <p className="mt-0.5 text-slate-400">{step.task}</p>
                </div>
              </li>
            ))}
          </ol>
        </section>
      )}

      {/* Loading Thread State */}
      {isLoadingThread && (
        <div className="flex items-center justify-center gap-2.5 rounded-2xl border border-slate-800 bg-slate-900/60 py-10 text-sm text-slate-300">
          <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
          <span>Loading saved history...</span>
        </div>
      )}

      {/* Empty Studio Fallback */}
      {showEmptyWorkspace && (
        <section className="mt-2 rounded-3xl border border-slate-800/80 bg-gradient-to-b from-slate-900/90 to-slate-950/90 p-6 shadow-xl shadow-slate-950/70 sm:p-8">
          <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-indigo-500/15 ring-1 ring-indigo-500/30">
            <Sparkles className="h-5 w-5 text-indigo-400" />
          </div>
          <h2 className="mt-4 text-xl font-semibold tracking-tight text-slate-50">
            Research Studio Workspace
          </h2>
          <p className="mt-1.5 max-w-2xl text-sm leading-relaxed text-slate-400">
            Enter a question below to launch the Research Agent or stream live stage-by-stage
            updates across Team Manager, Research, Writer, and Reviewer agents.
          </p>

          <div className="mt-5 flex flex-wrap gap-2">
            {STARTER_PROMPTS.map((prompt) => (
              <button
                key={prompt}
                type="button"
                onClick={() => onSelectStarterPrompt(prompt)}
                className="rounded-xl border border-slate-800 bg-slate-900/80 px-3 py-2 text-left text-xs text-slate-300 transition hover:border-indigo-500/40 hover:bg-slate-800 hover:text-indigo-200"
              >
                {prompt}
              </button>
            ))}
          </div>
        </section>
      )}

      {/* Standalone Saved History Report View (GET /history/{id}) */}
      {selectedHistoryReport && !activeMessages && (
        <div className="space-y-4">
          <div className="flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-900/70 px-3.5 py-2 text-xs text-slate-300">
            <BookOpenCheck className="h-4 w-4 text-emerald-400" />
            <span className="font-medium">Saved Research Report</span>
            <span className="text-slate-500">·</span>
            <span className="truncate text-slate-400">{selectedHistoryReport.question}</span>
          </div>
          <ResearchReportCard report={selectedHistoryReport} />
        </div>
      )}

      {/* Persisted Conversation Messages (GET /conversations/{id}) */}
      {activeMessages && (
        <div className="space-y-4">
          {activeConversationTitle && (
            <div className="flex items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-900/70 px-3.5 py-2 text-xs text-slate-300">
              <span className="font-medium text-slate-200">
                Conversation: {activeConversationTitle}
              </span>
              <span className="text-slate-400">{activeMessages.length} messages</span>
            </div>
          )}

          {activeMessages.length === 0 && !isSubmitting && sessionTurns.length === 0 && (
            <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 px-4 py-8 text-center text-xs text-slate-400">
              This conversation is empty. Send a question below to start researching.
            </div>
          )}

          {activeMessages.map((msg) => {
            const linkedWorkflow =
              msg.workflow ??
              workflowsByMessageId[msg.id] ??
              (msg.research_id ? workflowsByResearchId[msg.research_id] : undefined) ??
              null;
            const linkedReport =
              (msg.research_id ? linkedReportsById[msg.research_id] : undefined) ??
              linkedWorkflow?.research_report ??
              undefined;
            if (msg.role === "user") {
              return (
                <div key={msg.id} className="flex justify-end">
                  <div className="flex max-w-[85%] items-start gap-2.5 rounded-2xl border border-indigo-500/30 bg-indigo-600/20 px-4 py-3 text-sm text-slate-100">
                    <User className="mt-0.5 h-4 w-4 shrink-0 text-indigo-300" />
                    <p className="whitespace-pre-wrap leading-relaxed">{msg.content}</p>
                  </div>
                </div>
              );
            }

            if (linkedReport) {
              return (
                <ResearchReportCard
                  key={msg.id}
                  report={linkedReport}
                  workflow={linkedWorkflow}
                />
              );
            }

            return (
              <div key={msg.id} className="flex justify-start">
                <div className="flex max-w-[92%] items-start gap-3 rounded-2xl border border-slate-800 bg-slate-900/80 px-4 py-3.5 text-sm text-slate-200">
                  <Bot className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                  <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-slate-200">
                    {msg.content}
                  </pre>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Live Session Research Turns (when not already shown via activeMessages) */}
      {!activeMessages &&
        sessionTurns.map((turn) => (
          <div key={turn.id} className="space-y-4">
            <div className="flex justify-end">
              <div className="flex max-w-[85%] items-start gap-2.5 rounded-2xl border border-indigo-500/30 bg-indigo-600/20 px-4 py-3 text-sm text-slate-100">
                <User className="mt-0.5 h-4 w-4 shrink-0 text-indigo-300" />
                <p className="whitespace-pre-wrap leading-relaxed">{turn.userQuestion}</p>
              </div>
            </div>

            {turn.report ? (
              <ResearchReportCard report={turn.report} workflow={turn.workflow} />
            ) : turn.assistantText ? (
              <div className="flex justify-start">
                <div className="flex max-w-[92%] items-start gap-3 rounded-2xl border border-slate-800 bg-slate-900/80 px-4 py-3.5 text-sm text-slate-200">
                  <Bot className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                  <p className="whitespace-pre-wrap leading-relaxed">{turn.assistantText}</p>
                </div>
              </div>
            ) : null}
          </div>
        ))}

      {/* Loading Response Indicator */}
      {isSubmitting && (
        <div className="flex items-center gap-3 rounded-2xl border border-indigo-500/30 bg-slate-900/90 px-4 py-3.5 text-sm text-slate-200 shadow-lg">
          <Loader2 className="h-5 w-5 animate-spin text-indigo-400" />
          <div>
            <p className="font-medium text-slate-100">
              {activeMode === "workflow"
                ? "Multi-agent workflow running..."
                : "Research Agent analyzing question..."}
            </p>
            <p className="text-xs text-slate-400">
              Tracking real stage updates from the FastAPI backend.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
