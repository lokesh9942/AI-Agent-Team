import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Compass, Globe, Layers, Loader2, Send, Sparkles } from "lucide-react";
import type { ExecutionMode, WebSearchToggle, WorkflowTypeOption } from "../types/api";
import { MAX_QUESTION_LENGTH, validatePromptQuestion } from "../utils/workspaceState";

interface PromptInputProps {
  value: string;
  onChange: (next: string) => void;
  mode: ExecutionMode;
  onModeChange: (next: ExecutionMode) => void;
  workflowType: WorkflowTypeOption | null;
  onWorkflowTypeChange: (next: WorkflowTypeOption | null) => void;
  webSearch: WebSearchToggle;
  onWebSearchChange: (next: WebSearchToggle) => void;
  isSubmitting: boolean;
  isLoadingThread?: boolean;
  focusTrigger?: number;
  onSubmit: (question: string) => void;
  onPreviewPlan: (question: string) => void;
}

const WORKFLOW_SCOPE_OPTIONS: readonly {
  value: WorkflowTypeOption | null;
  label: string;
}[] = [
  { value: null, label: "Auto" },
  { value: "research_only", label: "Research Only" },
  { value: "research_and_writing", label: "Research + Write" },
  { value: "research_writing_review", label: "Single Pass" },
  { value: "full_multi_agent", label: "Full Team" },
];

export function PromptInput({
  value,
  onChange,
  mode,
  onModeChange,
  workflowType,
  onWorkflowTypeChange,
  webSearch,
  onWebSearchChange,
  isSubmitting,
  isLoadingThread = false,
  focusTrigger = 0,
  onSubmit,
  onPreviewPlan,
}: PromptInputProps) {
  const [validationError, setValidationError] = useState<string | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const isBusy = isSubmitting || isLoadingThread;

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [value]);

  useEffect(() => {
    if (focusTrigger > 0) {
      textareaRef.current?.focus();
    }
  }, [focusTrigger]);

  const validatePrompt = (): string | null => {
    const check = validatePromptQuestion(value);
    if (check.error || !check.value) {
      setValidationError(check.error ?? "Please enter a valid question.");
      textareaRef.current?.focus();
      return null;
    }
    setValidationError(null);
    return check.value;
  };

  const handleSend = () => {
    if (isBusy) return;
    const trimmed = validatePrompt();
    if (trimmed) {
      onSubmit(trimmed);
    }
  };

  const handlePlan = () => {
    if (isBusy) return;
    const trimmed = validatePrompt();
    if (trimmed) {
      onPreviewPlan(trimmed);
    }
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (!isBusy) {
        handleSend();
      }
    }
  };

  return (
    <div className="border-t border-slate-800/80 bg-slate-950/95 px-4 py-3.5 backdrop-blur-md sm:px-6">
      <div className="mx-auto max-w-5xl">
        {/* Controls Toolbar */}
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <div
              role="group"
              aria-label="Execution mode"
              className="inline-flex rounded-xl border border-slate-800 bg-slate-900/90 p-0.5"
            >
              <button
                type="button"
                onClick={() => onModeChange("research")}
                disabled={isBusy}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 font-medium transition ${
                  mode === "research"
                    ? "bg-indigo-600 text-white shadow-xs"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Sparkles className="h-3 w-3" />
                <span>Research Report</span>
              </button>
              <button
                type="button"
                onClick={() => onModeChange("workflow")}
                disabled={isBusy}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 font-medium transition ${
                  mode === "workflow"
                    ? "bg-indigo-600 text-white shadow-xs"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Layers className="h-3 w-3" />
                <span>Full Team Workflow</span>
              </button>
            </div>

            <div
              role="group"
              aria-label="Web search mode"
              className="inline-flex items-center rounded-xl border border-slate-800 bg-slate-900/90 p-0.5"
            >
              <span className="inline-flex items-center gap-1 px-2 text-slate-500">
                <Globe className="h-3 w-3" />
                <span className="hidden sm:inline">Search:</span>
              </span>
              {(["auto", "on", "off"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  onClick={() => onWebSearchChange(option)}
                  disabled={isBusy}
                  className={`rounded-lg px-2 py-1 capitalize transition ${
                    webSearch === option
                      ? "bg-slate-800 font-medium text-emerald-300"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {option}
                </button>
              ))}
            </div>
          </div>

          <div className="hidden items-center gap-2 text-[11px] text-slate-500 md:inline-flex">
            {value.trim().length > 1600 && (
              <span
                className={
                  value.trim().replace(/\s+/g, " ").length > MAX_QUESTION_LENGTH
                    ? "font-mono text-rose-400"
                    : "font-mono text-amber-300"
                }
              >
                {value.trim().replace(/\s+/g, " ").length}/{MAX_QUESTION_LENGTH}
              </span>
            )}
            <span>Enter to send · Shift+Enter for new line</span>
          </div>
        </div>

        {/* Workflow Scope Selector (only when Team Workflow mode is selected) */}
        {mode === "workflow" && (
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div
              role="group"
              aria-label="Workflow scope"
              className="inline-flex flex-wrap items-center gap-1 rounded-xl border border-slate-800/80 bg-slate-900/70 p-0.5"
            >
              <span className="px-2 text-[11px] text-slate-500">Scope:</span>
              {WORKFLOW_SCOPE_OPTIONS.map((opt) => (
                <button
                  key={opt.label}
                  type="button"
                  onClick={() => onWorkflowTypeChange(opt.value)}
                  disabled={isBusy}
                  className={`rounded-lg px-2 py-1 text-[11px] transition ${
                    workflowType === opt.value
                      ? "bg-slate-800 font-medium text-indigo-300"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={handlePlan}
              disabled={isBusy}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-800 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-300 transition hover:border-indigo-500/40 hover:bg-slate-800 hover:text-indigo-200 disabled:opacity-60"
            >
              <Compass className="h-3 w-3 text-indigo-400" />
              <span>Preview Team Plan</span>
            </button>
          </div>
        )}

        {/* Input Box */}
        <div
          className={`flex items-end gap-2 rounded-2xl border bg-slate-900/90 p-2 shadow-lg transition focus-within:ring-2 ${
            validationError
              ? "border-rose-500/60 focus-within:ring-rose-500/20"
              : "border-slate-800 focus-within:border-indigo-500/60 focus-within:ring-indigo-500/20"
          }`}
        >
          <textarea
            ref={textareaRef}
            rows={2}
            value={value}
            onChange={(e) => {
              onChange(e.target.value);
              if (validationError && !validatePromptQuestion(e.target.value).error) {
                setValidationError(null);
              }
            }}
            onKeyDown={handleKeyDown}
            disabled={isBusy}
            placeholder="Ask a research or study question (e.g., How does photosynthesis work?)..."
            aria-label="Research question input"
            className="max-h-44 min-h-[48px] flex-1 resize-none bg-transparent px-2.5 py-2 text-sm text-slate-100 placeholder-slate-500 focus:outline-none disabled:opacity-60"
          />

          <button
            type="button"
            onClick={handleSend}
            disabled={isBusy}
            aria-label="Send research question"
            className="inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded-xl bg-indigo-600 px-4 text-sm font-medium text-white shadow-sm transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {isSubmitting ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Send className="h-4 w-4" />
            )}
            <span>{isSubmitting ? "Running" : "Send"}</span>
          </button>
        </div>

        {validationError && (
          <p role="alert" className="mt-1.5 px-1 text-xs text-rose-400">
            {validationError}
          </p>
        )}
      </div>
    </div>
  );
}
