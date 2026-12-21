import { AlertTriangle, BookOpenCheck, Bot, Loader2, Sparkles, User, X } from "lucide-react";
import type {
  ConversationMessage,
  ExecutionMode,
  ResearchHistoryItem,
  ResearchResponse,
  WorkflowResponse,
} from "../types/api";
import { ResearchReportCard } from "./ResearchReportCard";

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
  isLoadingThread,
  isSubmitting,
  activeMode,
  errorMessage,
  onDismissError,
  onSelectStarterPrompt,
}: ChatThreadProps) {
  const showWelcome =
    !isLoadingThread &&
    !selectedHistoryReport &&
    sessionTurns.length === 0 &&
    (!activeMessages || activeMessages.length === 0);

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-5 px-4 py-6 sm:px-6">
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

      {/* Loading Thread State */}
      {isLoadingThread && (
        <div className="flex items-center justify-center gap-2.5 rounded-2xl border border-slate-800 bg-slate-900/60 py-10 text-sm text-slate-300">
          <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
          <span>Loading saved history...</span>
        </div>
      )}

      {/* Welcome Screen */}
      {showWelcome && (
        <section className="animate-fade-slide-up mt-4 rounded-3xl border border-slate-800/80 bg-gradient-to-b from-slate-900/90 to-slate-950/90 p-6 shadow-2xl shadow-slate-950/70 sm:p-8">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500/20 to-violet-500/20 ring-1 ring-indigo-500/30">
            <Sparkles className="h-6 w-6 text-indigo-400" />
          </div>

          <h2 className="mt-4 text-2xl font-semibold tracking-tight text-slate-50">
            Smart Research &amp; Study Assistant
          </h2>
          <p className="mt-2 max-w-2xl text-sm leading-relaxed text-slate-400">
            Ask any research or study question below. The FastAPI multi-agent backend verifies
            retrieved sources, structures reports with Gemini, and saves results to your local
            SQLite history.
          </p>

          <div className="mt-6 grid gap-3 sm:grid-cols-3">
            <div className="rounded-xl border border-slate-800/80 bg-slate-900/60 p-3.5">
              <p className="text-xs font-semibold text-indigo-300">1. Research Agent</p>
              <p className="mt-1 text-xs leading-relaxed text-slate-400">
                Retrieves Tavily web snippets (when configured) and structures key findings.
              </p>
            </div>
            <div className="rounded-xl border border-slate-800/80 bg-slate-900/60 p-3.5">
              <p className="text-xs font-semibold text-emerald-300">2. Writer &amp; Reviewer</p>
              <p className="mt-1 text-xs leading-relaxed text-slate-400">
                Workflow mode turns reports into study notes and checks clarity &amp; structure.
              </p>
            </div>
            <div className="rounded-xl border border-slate-800/80 bg-slate-900/60 p-3.5">
              <p className="text-xs font-semibold text-violet-300">3. Persistent History</p>
              <p className="mt-1 text-xs leading-relaxed text-slate-400">
                Browse previous conversations and saved reports anytime in the left sidebar.
              </p>
            </div>
          </div>

          <div className="mt-6">
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Try a starter question
            </p>
            <div className="mt-2.5 flex flex-wrap gap-2">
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
            const linkedReport = msg.research_id ? linkedReportsById[msg.research_id] : undefined;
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
              return <ResearchReportCard key={msg.id} report={linkedReport} />;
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
        <div className="animate-fade-slide-up flex items-center gap-3 rounded-2xl border border-indigo-500/30 bg-slate-900/90 px-4 py-4 text-sm text-slate-200 shadow-lg">
          <Loader2 className="h-5 w-5 animate-spin text-indigo-400" />
          <div>
            <p className="font-medium text-slate-100">
              {activeMode === "workflow"
                ? "Multi-agent workflow running..."
                : "Research Agent analyzing question..."}
            </p>
            <p className="text-xs text-slate-400">
              Communicating with the FastAPI backend and waiting for the real response.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
