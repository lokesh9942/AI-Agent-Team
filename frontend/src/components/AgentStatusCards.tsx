import type { ComponentType } from "react";
import {
  AlertCircle,
  BookOpen,
  Bot,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Loader2,
  PenTool,
  SkipForward,
} from "lucide-react";
import type { AgentCardViewModel, AgentKey, AgentUiStatus } from "../utils/workflowProgress";

interface AgentStatusCardsProps {
  agents: AgentCardViewModel[];
  recoveryHint?: string | null;
  errorStage?: string | null;
  errorCode?: string | null;
}

const AGENT_ICON_MAP: Record<AgentKey, ComponentType<{ className?: string }>> = {
  team_manager: Bot,
  research: BookOpen,
  writer: PenTool,
  reviewer: ClipboardCheck,
};

const CARD_STYLE_MAP: Record<
  AgentUiStatus,
  { border: string; badge: string; label: string; iconWrap: string }
> = {
  waiting: {
    border: "border-slate-800/90 bg-slate-900/65",
    badge: "border-slate-700 bg-slate-800/90 text-slate-300",
    label: "Waiting",
    iconWrap: "bg-slate-800/90 text-slate-300",
  },
  running: {
    border: "border-sky-500/60 bg-sky-950/25 shadow-lg shadow-sky-950/40",
    badge: "border-sky-500/40 bg-sky-500/20 text-sky-200",
    label: "Running",
    iconWrap: "bg-sky-500/20 text-sky-300",
  },
  completed: {
    border: "border-emerald-500/40 bg-slate-900/80",
    badge: "border-emerald-500/35 bg-emerald-500/15 text-emerald-300",
    label: "Completed",
    iconWrap: "bg-emerald-500/15 text-emerald-300",
  },
  skipped: {
    border: "border-dashed border-slate-800 bg-slate-950/55",
    badge: "border-slate-800 bg-slate-900 text-slate-400",
    label: "Skipped",
    iconWrap: "bg-slate-900 text-slate-500",
  },
  failed: {
    border: "border-rose-500/50 bg-rose-950/25",
    badge: "border-rose-500/40 bg-rose-500/15 text-rose-300",
    label: "Failed",
    iconWrap: "bg-rose-500/20 text-rose-300",
  },
};

function StatusChipIcon({ status }: { status: AgentUiStatus }) {
  if (status === "running") return <Loader2 className="h-3 w-3 animate-spin" />;
  if (status === "completed") return <CheckCircle2 className="h-3 w-3" />;
  if (status === "failed") return <AlertCircle className="h-3 w-3" />;
  if (status === "skipped") return <SkipForward className="h-3 w-3" />;
  return <Clock className="h-3 w-3" />;
}

export function AgentStatusCards({
  agents,
  recoveryHint,
  errorStage,
  errorCode,
}: AgentStatusCardsProps) {
  return (
    <section aria-label="AI Agent Status Cards" className="grid grid-cols-1 gap-3 md:grid-cols-2">
      {agents.map((agent) => {
        const Icon = AGENT_ICON_MAP[agent.key];
        const styles = CARD_STYLE_MAP[agent.status];
        const showErrorRecovery =
          agent.status === "failed" && recoveryHint && (!errorStage || errorStage === agent.key);

        return (
          <article
            key={agent.key}
            data-agent-card={agent.key}
            data-agent-status={agent.status}
            className={`flex flex-col justify-between rounded-2xl border p-4 transition-colors ${styles.border}`}
          >
            <div>
              {/* Card Header */}
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-2.5 min-w-0">
                  <div
                    className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${styles.iconWrap}`}
                  >
                    <Icon className="h-4 w-4" />
                  </div>
                  <div className="min-w-0">
                    <h3 className="truncate text-sm font-semibold text-slate-100">{agent.name}</h3>
                    <p className="mt-0.5 text-xs leading-snug text-slate-400">
                      {agent.roleSummary}
                    </p>
                  </div>
                </div>

                <span
                  className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${styles.badge}`}
                >
                  <StatusChipIcon status={agent.status} />
                  <span>{styles.label}</span>
                </span>
              </div>

              {/* Metadata Strip */}
              <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px]">
                <span className="rounded-md border border-slate-800 bg-slate-950/70 px-2 py-0.5 text-slate-400">
                  {agent.selectionLabel}
                </span>
                {agent.attempts > 0 && (
                  <span className="rounded-md border border-slate-800 bg-slate-950/70 px-2 py-0.5 font-mono text-slate-400">
                    Attempts: {agent.attempts}
                  </span>
                )}
              </div>

              {/* Current Task */}
              <div className="mt-3 rounded-xl border border-slate-800/80 bg-slate-950/55 px-3 py-2">
                <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                  Current Task
                </p>
                <p className="mt-0.5 text-xs leading-relaxed text-slate-300">
                  {agent.currentTask}
                </p>
              </div>
            </div>

            {/* Execution Result or Error Output */}
            {agent.errorMessage ? (
              <div className="mt-2.5 rounded-xl border border-rose-500/35 bg-rose-950/35 px-3 py-2 text-xs text-rose-200">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-rose-300">
                    Error Detail
                  </p>
                  {errorCode && (
                    <span className="font-mono text-[10px] text-rose-300/90">{errorCode}</span>
                  )}
                </div>
                <p className="mt-0.5 leading-relaxed">{agent.errorMessage}</p>
                {showErrorRecovery && (
                  <p className="mt-1.5 border-t border-rose-500/20 pt-1.5 text-[11px] text-amber-200/90">
                    Suggested Fix: {recoveryHint}
                  </p>
                )}
              </div>
            ) : agent.executionResult ? (
              <div className="mt-2.5 rounded-xl border border-slate-800/70 bg-slate-950/40 px-3 py-2">
                <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                  Execution Result
                </p>
                <p className="mt-0.5 text-xs leading-relaxed text-slate-300">
                  {agent.executionResult}
                </p>
              </div>
            ) : null}
          </article>
        );
      })}
    </section>
  );
}
