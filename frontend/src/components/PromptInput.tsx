import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Globe, Layers, Loader2, Send, Sparkles } from "lucide-react";
import type { ExecutionMode, WebSearchToggle } from "../types/api";

interface PromptInputProps {
  value: string;
  onChange: (next: string) => void;
  mode: ExecutionMode;
  onModeChange: (next: ExecutionMode) => void;
  webSearch: WebSearchToggle;
  onWebSearchChange: (next: WebSearchToggle) => void;
  isSubmitting: boolean;
  onSubmit: (question: string) => void;
}

export function PromptInput({
  value,
  onChange,
  mode,
  onModeChange,
  webSearch,
  onWebSearchChange,
  isSubmitting,
  onSubmit,
}: PromptInputProps) {
  const [validationError, setValidationError] = useState<string | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [value]);

  const handleSend = () => {
    const trimmed = value.trim();
    if (!trimmed) {
      setValidationError("Please enter a research or study question before sending.");
      textareaRef.current?.focus();
      return;
    }
    setValidationError(null);
    onSubmit(trimmed);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (!isSubmitting) {
        handleSend();
      }
    }
  };

  return (
    <div className="border-t border-slate-800/80 bg-slate-950/90 px-4 py-3.5 backdrop-blur-md sm:px-6">
      <div className="mx-auto max-w-4xl">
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
                disabled={isSubmitting}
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
                disabled={isSubmitting}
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
                  disabled={isSubmitting}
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

          <span className="hidden text-[11px] text-slate-500 sm:inline">
            Enter to send · Shift+Enter for new line
          </span>
        </div>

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
              if (validationError && e.target.value.trim()) {
                setValidationError(null);
              }
            }}
            onKeyDown={handleKeyDown}
            disabled={isSubmitting}
            placeholder="Ask a research or study question (e.g., How does photosynthesis work?)..."
            aria-label="Research question input"
            className="max-h-44 min-h-[48px] flex-1 resize-none bg-transparent px-2.5 py-2 text-sm text-slate-100 placeholder-slate-500 focus:outline-none disabled:opacity-60"
          />

          <button
            type="button"
            onClick={handleSend}
            disabled={isSubmitting}
            aria-label="Send research question"
            className="inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded-xl bg-indigo-600 px-4 text-sm font-medium text-white shadow-sm transition hover:bg-indigo-500 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-60"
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
