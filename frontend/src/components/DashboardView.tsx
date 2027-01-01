import { useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Bot,
  Database,
  FileText,
  Globe,
  Layers,
  MessageSquare,
  RefreshCw,
  Server,
  Sparkles,
  X,
} from "lucide-react";
import {
  checkRedisHealth,
  classifyRedisHealthError,
  isRedisHealthReachable,
} from "../services/api";
import type {
  ConversationSummary,
  ExecutionMode,
  ResearchHistoryItem,
  WorkflowTypeOption,
} from "../types/api";
import {
  WORKFLOW_MODE_CATALOG,
  type DashboardStats,
  type ProgressTrackerState,
} from "../utils/workflowProgress";
import { AgentStatusCards } from "./AgentStatusCards";

interface DashboardViewProps {
  stats: DashboardStats;
  tracker: ProgressTrackerState;
  conversations: ConversationSummary[];
  historyItems: ResearchHistoryItem[];
  isLoadingData: boolean;
  selectedMode: ExecutionMode;
  selectedWorkflowType: WorkflowTypeOption | null;
  errorMessage?: string | null;
  onDismissError?: () => void;
  onRefreshDashboard: () => void;
  onSelectMode: (mode: ExecutionMode, workflowType: WorkflowTypeOption | null) => void;
  onSelectConversation: (conversationId: string) => void;
  onSelectHistoryItem: (researchId: string) => void;
  onSelectStarterPrompt: (prompt: string) => void;
  onOpenStudio: () => void;
}

const STARTER_PROMPTS = [
  "How does photosynthesis convert sunlight into chemical energy?",
  "How do Python generators save memory compared to lists?",
  "Explain how SQLite handles transactions and foreign keys",
];

function formatDate(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
}

type RedisCheckState = "idle" | "loading" | "reachable" | "unavailable" | "error";

export function DashboardView({
  stats,
  tracker,
  conversations,
  historyItems,
  isLoadingData,
  selectedMode,
  selectedWorkflowType,
  errorMessage,
  onDismissError,
  onRefreshDashboard,
  onSelectMode,
  onSelectConversation,
  onSelectHistoryItem,
  onSelectStarterPrompt,
  onOpenStudio,
}: DashboardViewProps) {
  const [redisState, setRedisState] = useState<RedisCheckState>("idle");
  const [redisDetail, setRedisDetail] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  const isCheckingRef = useRef(false);
  const redisAbortControllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      redisAbortControllerRef.current?.abort();
      redisAbortControllerRef.current = null;
      isCheckingRef.current = false;
    };
  }, []);

  const handleCheckRedis = async () => {
    if (isCheckingRef.current) {
      return;
    }
    isCheckingRef.current = true;
    const controller = new AbortController();
    redisAbortControllerRef.current = controller;
    setRedisState("loading");
    setRedisDetail(null);
    try {
      const result = await checkRedisHealth({ signal: controller.signal });
      if (!isMountedRef.current || controller.signal.aborted) {
        return;
      }
      if (isRedisHealthReachable(result)) {
        setRedisState("reachable");
        setRedisDetail("Redis responded to PING.");
      } else {
        setRedisState("error");
        setRedisDetail("Unexpected response format from /health/redis.");
      }
    } catch (err) {
      if (
        !isMountedRef.current ||
        controller.signal.aborted ||
        (err instanceof Error && err.name === "AbortError")
      ) {
        return;
      }
      const classified = classifyRedisHealthError(err);
      setRedisState(classified.state);
      setRedisDetail(classified.detail);
    } finally {
      if (redisAbortControllerRef.current === controller) {
        redisAbortControllerRef.current = null;
        isCheckingRef.current = false;
      }
    }
  };

  const redisStatusLabel =
    redisState === "loading"
      ? "Checking..."
      : redisState === "reachable"
        ? "Reachable"
        : redisState === "unavailable"
          ? "Unavailable"
          : redisState === "error"
            ? "Error"
            : "Not checked";

  const redisDotClass =
    redisState === "reachable"
      ? "bg-emerald-400"
      : redisState === "unavailable"
        ? "bg-amber-400"
        : redisState === "error"
          ? "bg-rose-400"
          : redisState === "loading"
            ? "bg-sky-400 animate-pulse"
            : "bg-slate-500";

  const statusLabel =
    stats.backendOnline === true
      ? "Backend Online"
      : stats.backendOnline === false
        ? "Backend Offline"
        : "Checking Backend...";

  const recentReports = historyItems.slice(0, 5);
  const recentConversations = conversations.slice(0, 5);

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-5 px-4 py-5 sm:px-6 sm:py-6">
      {errorMessage && (
        <div
          role="alert"
          className="animate-fade-slide-up flex items-start justify-between gap-3 rounded-2xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-100"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <div>
              <p className="font-medium text-rose-200">Action Error</p>
              <p className="mt-0.5 text-xs leading-relaxed text-rose-200/90">{errorMessage}</p>
            </div>
          </div>
          {onDismissError && (
            <button
              type="button"
              onClick={onDismissError}
              aria-label="Dismiss dashboard error"
              className="rounded-lg p-1 text-rose-300 hover:bg-rose-900/50 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>
      )}

      {/* Project Overview & Status Banner */}
      <section className="rounded-3xl border border-slate-800/90 bg-gradient-to-br from-slate-900/95 via-slate-900/85 to-slate-950 p-5 shadow-xl shadow-slate-950/60 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-2xl">
            <div className="inline-flex items-center gap-2 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-3 py-1 text-xs font-medium text-indigo-300">
              <Bot className="h-3.5 w-3.5" />
              <span>Multi-Agent Research &amp; Study Dashboard</span>
            </div>

            <h2 className="mt-3 text-xl font-semibold tracking-tight text-slate-50 sm:text-2xl">
              AI Agent Team – Smart Research &amp; Study Assistant
            </h2>
            <p className="mt-1.5 text-sm leading-relaxed text-slate-400">
              Coordinate Team Manager, Research, Writer, and Reviewer agents, inspect real
              backend progress, and revisit saved research reports and study conversations.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onRefreshDashboard}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/80 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 transition hover:border-slate-600 hover:bg-slate-800"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isLoadingData ? "animate-spin" : ""}`} />
              <span>Refresh</span>
            </button>

            <button
              type="button"
              onClick={onOpenStudio}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white shadow-sm transition hover:bg-indigo-500"
            >
              <span>Open Research Studio</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Real Metrics Grid (zero fabricated statistics) */}
        <div className="mt-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className="rounded-2xl border border-slate-800/80 bg-slate-950/65 p-3.5">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>Application Status</span>
              <Server className="h-4 w-4 text-slate-500" />
            </div>
            <p className="mt-2 flex items-center gap-2 text-base font-semibold text-slate-100">
              <span
                className={`h-2.5 w-2.5 rounded-full ${
                  stats.backendOnline === true
                    ? "bg-emerald-400"
                    : stats.backendOnline === false
                      ? "bg-rose-400"
                      : "bg-slate-500"
                }`}
              />
              <span>{statusLabel}</span>
            </p>
            <p className="mt-1 truncate text-[11px] text-slate-500">
              {stats.serviceVersion
                ? `${stats.serviceName} v${stats.serviceVersion}`
                : "FastAPI /health check"}
            </p>
          </div>

          <div className="rounded-2xl border border-slate-800/80 bg-slate-950/65 p-3.5">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>Total Conversations</span>
              <MessageSquare className="h-4 w-4 text-indigo-400" />
            </div>
            <p className="mt-2 text-2xl font-semibold tracking-tight text-slate-50">
              {stats.conversationsTotal !== null ? stats.conversationsTotal : "—"}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">From SQLite GET /conversations</p>
          </div>

          <div className="rounded-2xl border border-slate-800/80 bg-slate-950/65 p-3.5">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>Saved Research</span>
              <FileText className="h-4 w-4 text-emerald-400" />
            </div>
            <p className="mt-2 text-2xl font-semibold tracking-tight text-slate-50">
              {stats.historyTotal !== null ? stats.historyTotal : "—"}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">Persisted reports in GET /history</p>
          </div>

          <div className="rounded-2xl border border-slate-800/80 bg-slate-950/65 p-3.5">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>Web-Grounded Reports</span>
              <Globe className="h-4 w-4 text-sky-400" />
            </div>
            <p className="mt-2 text-2xl font-semibold tracking-tight text-slate-50">
              {stats.backendOnline === false && stats.loadedReportsCount === 0
                ? "—"
                : stats.webGroundedLoadedCount}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              {stats.loadedReportsCount > 0
                ? `Across ${stats.loadedReportsCount} loaded report${
                    stats.loadedReportsCount === 1 ? "" : "s"
                  }`
                : "No reports loaded yet"}
            </p>
          </div>
        </div>

        {/* Manual Redis Connectivity Diagnostic (never auto-polls) */}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800/80 bg-slate-950/65 px-3.5 py-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-slate-300">
              <Database className="h-3.5 w-3.5 shrink-0 text-slate-400" />
              <span>Redis Connectivity</span>
              <span className="text-[11px] text-slate-400">· Authenticated GET /health/redis</span>
            </div>
            <div
              role="status"
              aria-live="polite"
              aria-busy={redisState === "loading"}
              className="mt-1 flex flex-wrap items-center gap-2 text-xs"
            >
              <span
                aria-hidden="true"
                className={`h-2 w-2 shrink-0 rounded-full ${redisDotClass}`}
              />
              <span className="font-semibold text-slate-100">{redisStatusLabel}</span>
              {redisDetail && (
                <span className="text-[11px] text-slate-400">{redisDetail}</span>
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={() => void handleCheckRedis()}
            disabled={redisState === "loading"}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-slate-700/80 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-slate-600 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <RefreshCw className={`h-3.5 w-3.5 shrink-0 ${redisState === "loading" ? "animate-spin" : ""}`} />
            <span>{redisState === "loading" ? "Checking..." : "Check Redis"}</span>
          </button>
        </div>
      </section>

      {/* Agent Team Status Overview */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <Activity className="h-4 w-4 text-indigo-400" />
              <span>Agent Status Overview</span>
            </h3>
            <p className="text-xs text-slate-400">
              Reflects live or most recent backend execution state without simulated timers.
            </p>
          </div>
          {tracker.runMode !== "idle" && (
            <button
              type="button"
              onClick={onOpenStudio}
              className="text-xs font-medium text-indigo-300 hover:text-indigo-200 hover:underline"
            >
              Inspect latest run in Studio
            </button>
          )}
        </div>

        <AgentStatusCards
          agents={tracker.agents}
          recoveryHint={tracker.recoveryHint}
          errorStage={tracker.errorStage}
          errorCode={tracker.errorCode}
        />
      </section>

      {/* Available Workflow Modes */}
      <section className="rounded-2xl border border-slate-800/90 bg-slate-900/70 p-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <Layers className="h-4 w-4 text-emerald-400" />
              <span>Available Workflow Modes</span>
            </h3>
            <p className="mt-0.5 text-xs text-slate-400">
              Choose how the Team Manager and specialist agents collaborate on your next question.
            </p>
          </div>
        </div>

        <div className="mt-3.5 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
          {WORKFLOW_MODE_CATALOG.map((item) => {
            const isActive =
              item.executionMode === selectedMode &&
              (item.executionMode === "research" || item.workflowType === selectedWorkflowType);
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectMode(item.executionMode, item.workflowType)}
                className={`flex flex-col justify-between rounded-xl border p-3.5 text-left transition ${
                  isActive
                    ? "border-indigo-500/60 bg-indigo-500/15"
                    : "border-slate-800 bg-slate-950/55 hover:border-slate-700 hover:bg-slate-900"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-100">{item.label}</span>
                    {isActive && (
                      <span className="rounded-full bg-indigo-500/25 px-2 py-0.5 text-[10px] font-medium text-indigo-200">
                        Active
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-[11px] font-medium text-indigo-300/90">
                    {item.pipelineLabel}
                  </p>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-slate-400">{item.description}</p>
              </button>
            );
          })}
        </div>
      </section>

      {/* Recent Research Sessions & Conversations */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Recent Research Reports */}
        <div className="rounded-2xl border border-slate-800/90 bg-slate-900/70 p-4 sm:p-5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <FileText className="h-4 w-4 text-emerald-400" />
              <span>Recent Research Sessions</span>
            </h3>
            <span className="text-xs text-slate-500">
              {stats.historyTotal !== null ? `${stats.historyTotal} total` : "0 total"}
            </span>
          </div>

          {isLoadingData && recentReports.length === 0 ? (
            <div className="mt-3 space-y-2">
              {[1, 2, 3].map((slot) => (
                <div
                  key={slot}
                  className="h-14 animate-pulse rounded-xl border border-slate-800 bg-slate-950/60"
                />
              ))}
            </div>
          ) : recentReports.length === 0 ? (
            <div className="mt-3 rounded-xl border border-dashed border-slate-800 bg-slate-950/40 px-4 py-6 text-center">
              <p className="text-xs font-medium text-slate-400">No saved research reports yet</p>
              <p className="mt-1 text-[11px] text-slate-500">
                Submit a research question below to save structured reports here.
              </p>
            </div>
          ) : (
            <ul className="mt-3 space-y-2">
              {recentReports.map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    onClick={() => onSelectHistoryItem(item.id)}
                    className="flex w-full items-start justify-between gap-3 rounded-xl border border-slate-800/80 bg-slate-950/60 px-3.5 py-2.5 text-left transition hover:border-indigo-500/40 hover:bg-slate-900"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-xs font-semibold text-slate-100">{item.title}</p>
                      <p className="mt-0.5 truncate text-[11px] text-slate-400">{item.question}</p>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-[10px] text-slate-500">
                        <span
                          className={
                            item.web_search_used ? "text-emerald-400" : "text-slate-400"
                          }
                        >
                          {item.web_search_used ? "Web Search + AI" : "Gemini"}
                        </span>
                        <span>·</span>
                        <span>{item.model}</span>
                      </div>
                    </div>
                    <span className="shrink-0 text-[11px] text-slate-500">
                      {formatDate(item.created_at)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        {/* Recent Conversations */}
        <div className="rounded-2xl border border-slate-800/90 bg-slate-900/70 p-4 sm:p-5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <MessageSquare className="h-4 w-4 text-indigo-400" />
              <span>Recent Conversations</span>
            </h3>
            <span className="text-xs text-slate-500">
              {stats.conversationsTotal !== null ? `${stats.conversationsTotal} total` : "0 total"}
            </span>
          </div>

          {isLoadingData && recentConversations.length === 0 ? (
            <div className="mt-3 space-y-2">
              {[1, 2, 3].map((slot) => (
                <div
                  key={slot}
                  className="h-14 animate-pulse rounded-xl border border-slate-800 bg-slate-950/60"
                />
              ))}
            </div>
          ) : recentConversations.length === 0 ? (
            <div className="mt-3 rounded-xl border border-dashed border-slate-800 bg-slate-950/40 px-4 py-6 text-center">
              <p className="text-xs font-medium text-slate-400">No conversations yet</p>
              <p className="mt-1 text-[11px] text-slate-500">
                Start a query or create a named study session from the sidebar.
              </p>
            </div>
          ) : (
            <ul className="mt-3 space-y-2">
              {recentConversations.map((conv) => (
                <li key={conv.id}>
                  <button
                    type="button"
                    onClick={() => onSelectConversation(conv.id)}
                    className="flex w-full items-start justify-between gap-3 rounded-xl border border-slate-800/80 bg-slate-950/60 px-3.5 py-2.5 text-left transition hover:border-indigo-500/40 hover:bg-slate-900"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-xs font-semibold text-slate-100">{conv.title}</p>
                      <p className="mt-1 text-[11px] text-slate-400">
                        {conv.message_count}{" "}
                        {conv.message_count === 1 ? "message" : "messages"}
                      </p>
                    </div>
                    <span className="shrink-0 text-[11px] text-slate-500">
                      {formatDate(conv.updated_at)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      {/* Starter Questions */}
      <section className="rounded-2xl border border-slate-800/80 bg-slate-900/50 p-4">
        <p className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-slate-400">
          <Sparkles className="h-3.5 w-3.5 text-indigo-400" />
          <span>Try a starter question</span>
        </p>
        <div className="mt-2.5 flex flex-wrap gap-2">
          {STARTER_PROMPTS.map((prompt) => (
            <button
              key={prompt}
              type="button"
              onClick={() => onSelectStarterPrompt(prompt)}
              className="rounded-xl border border-slate-800 bg-slate-950/80 px-3 py-2 text-left text-xs text-slate-300 transition hover:border-indigo-500/40 hover:bg-slate-900 hover:text-indigo-200"
            >
              {prompt}
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}
