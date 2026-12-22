import { useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Layers,
  Loader2,
  RefreshCw,
  SkipForward,
  Terminal,
} from "lucide-react";
import {
  formatSnakeLabel,
  type AgentCardViewModel,
  type AgentUiStatus,
  type ProgressTrackerState,
} from "../utils/workflowProgress";

interface WorkflowPipelineProps {
  tracker: ProgressTrackerState;
}

const STATUS_BADGE_MAP: Record<
  AgentUiStatus,
  { label: string; nodeClasses: string; badgeClasses: string }
> = {
  waiting: {
    label: "Waiting",
    nodeClasses: "border-slate-800 bg-slate-900/70 text-slate-300",
    badgeClasses: "border-slate-700 bg-slate-800 text-slate-300",
  },
  running: {
    label: "Running",
    nodeClasses: "border-sky-400/70 bg-sky-950/40 text-sky-100 ring-2 ring-sky-500/25",
    badgeClasses: "border-sky-500/40 bg-sky-500/20 text-sky-200",
  },
  completed: {
    label: "Completed",
    nodeClasses: "border-emerald-500/40 bg-emerald-950/25 text-emerald-100",
    badgeClasses: "border-emerald-500/30 bg-emerald-500/15 text-emerald-300",
  },
  skipped: {
    label: "Skipped",
    nodeClasses: "border-dashed border-slate-800 bg-slate-950/50 text-slate-400",
    badgeClasses: "border-slate-700/80 bg-slate-900 text-slate-400",
  },
  failed: {
    label: "Failed",
    nodeClasses: "border-rose-500/50 bg-rose-950/35 text-rose-100",
    badgeClasses: "border-rose-500/40 bg-rose-500/15 text-rose-300",
  },
};

function StageStatusIcon({ status }: { status: AgentUiStatus }) {
  if (status === "running") return <Loader2 className="h-4 w-4 animate-spin text-sky-400" />;
  if (status === "completed") return <CheckCircle2 className="h-4 w-4 text-emerald-400" />;
  if (status === "failed") return <AlertCircle className="h-4 w-4 text-rose-400" />;
  if (status === "skipped") return <SkipForward className="h-4 w-4 text-slate-500" />;
  return <Clock className="h-4 w-4 text-slate-400" />;
}

function getExecutionStatusBadge(executionStatus: string): {
  label: string;
  classes: string;
} {
  switch (executionStatus) {
    case "running":
      return {
        label: "Running",
        classes: "border-sky-500/40 bg-sky-500/15 text-sky-300",
      };
    case "planned":
      return {
        label: "Team Plan Ready",
        classes: "border-indigo-500/40 bg-indigo-500/15 text-indigo-300",
      };
    case "completed":
      return {
        label: "Completed",
        classes: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
      };
    case "completed_with_recovery":
      return {
        label: "Completed with Recovery",
        classes: "border-amber-500/40 bg-amber-500/15 text-amber-300",
      };
    case "partial_failure":
      return {
        label: "Partial Failure",
        classes: "border-amber-500/40 bg-amber-500/15 text-amber-300",
      };
    case "failed":
      return {
        label: "Failed",
        classes: "border-rose-500/40 bg-rose-500/15 text-rose-300",
      };
    default:
      return {
        label: "Waiting",
        classes: "border-slate-700 bg-slate-800/80 text-slate-300",
      };
  }
}

function shortAgentLabel(agent: AgentCardViewModel): string {
  return agent.name.replace(" Agent", "");
}

export function WorkflowPipeline({ tracker }: WorkflowPipelineProps) {
  const [showEvents, setShowEvents] = useState(false);

  const overallBadge = getExecutionStatusBadge(tracker.executionStatus);
  const progressBarColor =
    tracker.executionStatus === "failed"
      ? "bg-rose-500"
      : tracker.executionStatus === "partial_failure" ||
          tracker.executionStatus === "completed_with_recovery"
        ? "bg-amber-500"
        : tracker.executionStatus === "completed"
          ? "bg-emerald-500"
          : "bg-indigo-500";

  return (
    <section
      aria-label="Workflow execution pipeline"
      className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-4 shadow-lg shadow-slate-950/50 sm:p-5"
    >
      {/* Header Row */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-indigo-300">
              <Layers className="h-3.5 w-3.5" />
              <span>Workflow Progress</span>
            </span>

            <span
              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${overallBadge.classes}`}
            >
              {tracker.executionStatus === "running" && (
                <Loader2 className="h-3 w-3 animate-spin" />
              )}
              <span>{overallBadge.label}</span>
            </span>

            {tracker.workflowType && (
              <span className="rounded-full border border-slate-700/80 bg-slate-950/80 px-2.5 py-0.5 text-[11px] text-slate-300">
                Mode: {formatSnakeLabel(tracker.workflowType)}
              </span>
            )}

            {tracker.taskType && tracker.runMode === "workflow" && (
              <span className="rounded-full border border-slate-800 bg-slate-950/60 px-2.5 py-0.5 text-[11px] text-slate-400">
                Task: {formatSnakeLabel(tracker.taskType)}
              </span>
            )}

            {tracker.revisionsPerformed > 0 && (
              <span className="inline-flex items-center gap-1 rounded-full border border-indigo-500/30 bg-indigo-500/15 px-2.5 py-0.5 text-[11px] text-indigo-300">
                <RefreshCw className="h-3 w-3" />
                <span>
                  {tracker.revisionsPerformed}{" "}
                  {tracker.revisionsPerformed === 1 ? "Revision" : "Revisions"}
                </span>
              </span>
            )}
          </div>

          {tracker.question && (
            <p className="mt-1.5 line-clamp-1 text-xs text-slate-400">
              Active Query: <span className="text-slate-200">{tracker.question}</span>
            </p>
          )}
        </div>

        <div className="flex items-center gap-2 text-xs">
          <span className="font-mono font-semibold text-slate-200">
            {tracker.percentComplete}%
          </span>
          <span className="text-slate-500">complete</span>
        </div>
      </div>

      {/* Overall Progress Bar */}
      <div
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={tracker.percentComplete}
        aria-label="Workflow completion percentage"
        className="mt-3 h-2 w-full overflow-hidden rounded-full bg-slate-950"
      >
        <div
          className={`h-full rounded-full transition-all duration-300 ${progressBarColor}`}
          style={{ width: `${Math.min(100, Math.max(0, tracker.percentComplete))}%` }}
        />
      </div>

      {/* Visual 4-Stage Pipeline: Team Manager -> Research -> Writer -> Reviewer */}
      <div className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:flex lg:items-stretch lg:gap-1.5">
        {tracker.agents.map((agent, idx) => {
          const style = STATUS_BADGE_MAP[agent.status];
          const isCurrent =
            tracker.currentStage === agent.key &&
            (agent.status === "running" || tracker.executionStatus === "failed");

          return (
            <div key={agent.key} className="flex items-center gap-1.5 lg:flex-1">
              <div
                data-stage-node={agent.key}
                data-stage-status={agent.status}
                className={`flex flex-1 flex-col justify-between rounded-xl border px-3 py-2.5 transition-colors ${style.nodeClasses} ${
                  isCurrent && agent.status === "running" ? "shadow-md shadow-sky-950/60" : ""
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <StageStatusIcon status={agent.status} />
                    <span className="truncate text-xs font-semibold text-slate-100">
                      {shortAgentLabel(agent)}
                    </span>
                  </div>
                  <span
                    className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-medium ${style.badgeClasses}`}
                  >
                    {agent.status === "skipped" && !agent.selected
                      ? "Not Selected"
                      : style.label}
                  </span>
                </div>

                <p className="mt-1.5 line-clamp-1 text-[11px] opacity-85">
                  {agent.errorMessage
                    ? agent.errorMessage
                    : agent.executionResult || agent.currentTask}
                </p>
              </div>

              {idx < tracker.agents.length - 1 && (
                <ArrowRight
                  aria-hidden="true"
                  className="hidden h-4 w-4 shrink-0 text-slate-600 lg:block"
                />
              )}
            </div>
          );
        })}
      </div>

      {/* Team Plan Reasoning or Recovery Actions */}
      {tracker.teamPlanReasoning && (
        <p className="mt-3 rounded-xl border border-slate-800/80 bg-slate-950/60 px-3 py-2 text-xs leading-relaxed text-slate-400">
          <span className="font-medium text-indigo-300">Routing Decision: </span>
          {tracker.teamPlanReasoning}
        </p>
      )}

      {tracker.recoveryActions.length > 0 && (
        <div className="mt-2.5 rounded-xl border border-amber-500/30 bg-amber-950/20 px-3 py-2 text-xs text-amber-200">
          <p className="font-medium">Recovery Actions Applied</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-amber-200/90">
            {tracker.recoveryActions.map((action, index) => (
              <li key={index}>{action}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Collapsible Backend Progress Event Log */}
      {tracker.events.length > 0 && (
        <div className="mt-3 border-t border-slate-800/80 pt-2.5">
          <button
            type="button"
            onClick={() => setShowEvents((prev) => !prev)}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 transition hover:text-slate-200"
          >
            <Terminal className="h-3.5 w-3.5" />
            <span>
              {showEvents
                ? `Hide Progress Log (${tracker.events.length})`
                : `View Progress Log (${tracker.events.length})`}
            </span>
            {showEvents ? (
              <ChevronUp className="h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" />
            )}
          </button>

          {showEvents && (
            <ul className="mt-2 max-h-40 space-y-1 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950/80 p-2.5 font-mono text-[11px] text-slate-300">
              {tracker.events.map((evt, index) => (
                <li key={index} className="leading-relaxed">
                  {evt}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
