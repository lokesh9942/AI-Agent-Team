import { useState } from "react";
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardCheck,
  Cpu,
  ExternalLink,
  Globe,
  Layers,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import type { ResearchHistoryItem, ResearchResponse, WorkflowResponse } from "../types/api";

interface ResearchReportCardProps {
  report: ResearchResponse | ResearchHistoryItem;
  workflow?: WorkflowResponse | null;
}

function isSafeHttpUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

export function ResearchReportCard({ report, workflow }: ResearchReportCardProps) {
  const [showStudyNotes, setShowStudyNotes] = useState(false);
  const [showReviewDetails, setShowReviewDetails] = useState(false);

  const isWebGrounded = report.knowledge_basis === "web_search_and_gemini" && report.sources.length > 0;
  const savedId = "id" in report ? report.id : report.research_id;

  return (
    <article className="animate-fade-slide-up overflow-hidden rounded-2xl border border-slate-800/90 bg-slate-900/70 shadow-xl shadow-slate-950/60">
      {/* Report Header & Metadata Badges */}
      <header className="border-b border-slate-800/80 bg-slate-900/95 px-5 py-4 sm:px-6">
        <div className="flex flex-wrap items-center gap-2 text-[11px] font-medium">
          <span className="inline-flex items-center gap-1 rounded-full border border-indigo-500/30 bg-indigo-500/15 px-2.5 py-0.5 text-indigo-300">
            <Cpu className="h-3 w-3" />
            <span>{report.model}</span>
          </span>

          <span className="inline-flex items-center gap-1 rounded-full border border-slate-700 bg-slate-800/80 px-2.5 py-0.5 text-slate-300">
            <Sparkles className="h-3 w-3 text-slate-400" />
            <span>Mode: {report.mode}</span>
          </span>

          <span
            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 ${
              isWebGrounded
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                : "border-amber-500/30 bg-amber-500/10 text-amber-300"
            }`}
          >
            <Globe className="h-3 w-3" />
            <span>
              {isWebGrounded ? "Web Search + Gemini" : "Gemini General Knowledge"}
            </span>
          </span>

          <span className="inline-flex items-center gap-1 rounded-full border border-slate-800 bg-slate-950/60 px-2.5 py-0.5 text-slate-400">
            <span>Web Search: {report.web_search_used ? "Enabled" : "Off"}</span>
          </span>

          {savedId && (
            <span className="inline-flex items-center gap-1 rounded-full border border-slate-700/80 bg-slate-800/60 px-2.5 py-0.5 text-slate-300">
              <CheckCircle2 className="h-3 w-3 text-emerald-400" />
              <span>Saved</span>
            </span>
          )}
        </div>

        <h2 className="mt-3 text-lg font-semibold tracking-tight text-slate-50 sm:text-xl">
          {report.title}
        </h2>

        {/* Request Summary */}
        <div className="mt-3 rounded-xl border border-slate-800/90 bg-slate-950/70 px-3.5 py-2.5 text-sm leading-relaxed text-slate-300">
          <span className="mr-1.5 text-xs font-semibold uppercase tracking-wider text-indigo-400">
            Request Summary:
          </span>
          {report.request_summary}
        </div>
      </header>

      {/* Sections & Key Points */}
      <div className="space-y-5 px-5 py-5 sm:px-6">
        <div className="grid gap-3.5">
          {report.sections.map((section, index) => (
            <section
              key={`${section.heading}-${index}`}
              className="rounded-xl border border-slate-800/80 bg-slate-950/50 p-4"
            >
              <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100 sm:text-base">
                <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-indigo-500/20 text-xs font-semibold text-indigo-300">
                  {index + 1}
                </span>
                <span>{section.heading}</span>
              </h3>
              <ul className="mt-2.5 space-y-2 pl-1">
                {section.key_points.map((point, pointIdx) => (
                  <li
                    key={pointIdx}
                    className="flex items-start gap-2.5 text-sm leading-relaxed text-slate-300"
                  >
                    <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-indigo-400/80" />
                    <span>{point}</span>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>

        {/* Conclusion */}
        <section className="rounded-xl border border-indigo-500/25 bg-indigo-950/20 p-4">
          <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-indigo-300">
            <BookOpen className="h-3.5 w-3.5" />
            <span>Conclusion</span>
          </h3>
          <p className="mt-1.5 text-sm leading-relaxed text-slate-200">{report.conclusion}</p>
        </section>

        {/* Source References */}
        <section className="rounded-xl border border-slate-800/80 bg-slate-950/60 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
              <Globe className="h-3.5 w-3.5 text-emerald-400" />
              <span>Source References ({report.sources.length})</span>
            </h3>

            {report.sources.length > 0 && (
              <span className="inline-flex items-center gap-1 text-[11px] text-amber-300/90">
                <ShieldAlert className="h-3 w-3" />
                <span>
                  {report.sources_opened_verified
                    ? "Sources verified"
                    : "Snippets retrieved; pages not opened"}
                </span>
              </span>
            )}
          </div>

          {report.source_verification_note && (
            <p className="mt-1.5 text-xs text-slate-400">{report.source_verification_note}</p>
          )}

          {report.sources.length === 0 ? (
            <p className="mt-2 text-xs text-slate-500">
              No external web citations were returned for this report.
            </p>
          ) : (
            <ul className="mt-3 space-y-2">
              {report.sources.map((source, idx) => {
                const safeHref = isSafeHttpUrl(source.url) ? source.url : null;
                return (
                  <li
                    key={`${source.url}-${idx}`}
                    className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 transition hover:border-slate-700"
                  >
                    <div className="flex items-start justify-between gap-2">
                      {safeHref ? (
                        <a
                          href={safeHref}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-300 hover:text-indigo-200 hover:underline"
                        >
                          <span>{source.title}</span>
                          <ExternalLink className="h-3 w-3 shrink-0" />
                        </a>
                      ) : (
                        <span className="text-xs font-semibold text-slate-300">
                          {source.title}
                        </span>
                      )}
                      <span className="shrink-0 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] uppercase text-slate-400">
                        {source.provider}
                      </span>
                    </div>
                    {source.description && (
                      <p className="mt-1 text-xs leading-relaxed text-slate-400">
                        {source.description}
                      </p>
                    )}
                    <p className="mt-1 truncate font-mono text-[11px] text-slate-500">
                      {source.url}
                    </p>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        {/* Optional Workflow Execution Summary (when POST /workflow or /workflow/stream ran) */}
        {workflow && (
          <section className="rounded-xl border border-slate-800/80 bg-slate-950/60 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
                <Layers className="h-3.5 w-3.5 text-indigo-400" />
                <span>
                  Multi-Agent Workflow · {workflow.workflow_type.replaceAll("_", " ")}
                </span>
              </div>

              {workflow.review_report && (
                <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                  Review Score: {workflow.review_report.quality_score}/100
                </span>
              )}
            </div>

            <div className="mt-2.5 flex flex-wrap gap-2">
              {workflow.stages.map((stage) => (
                <span
                  key={stage.stage}
                  title={stage.detail}
                  className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] ${
                    stage.status === "completed"
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                      : stage.status === "failed"
                        ? "border-rose-500/30 bg-rose-500/10 text-rose-300"
                        : "border-slate-800 bg-slate-900 text-slate-500"
                  }`}
                >
                  {stage.status === "failed" && <AlertCircle className="h-3 w-3" />}
                  <span>
                    {stage.agent_name}: {stage.status}
                  </span>
                </span>
              ))}
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-4">
              {workflow.study_notes && (
                <button
                  type="button"
                  onClick={() => setShowStudyNotes((prev) => !prev)}
                  className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-300 hover:text-indigo-200"
                >
                  {showStudyNotes ? (
                    <ChevronUp className="h-3.5 w-3.5" />
                  ) : (
                    <ChevronDown className="h-3.5 w-3.5" />
                  )}
                  <span>
                    {showStudyNotes ? "Hide Generated Study Notes" : "View Generated Study Notes"}
                  </span>
                </button>
              )}

              {workflow.review_report && (
                <button
                  type="button"
                  onClick={() => setShowReviewDetails((prev) => !prev)}
                  className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-300 hover:text-emerald-200"
                >
                  <ClipboardCheck className="h-3.5 w-3.5" />
                  <span>
                    {showReviewDetails ? "Hide Review Scorecard" : "View Review Scorecard"}
                  </span>
                </button>
              )}
            </div>

            {showStudyNotes && workflow.study_notes && (
              <pre className="mt-2.5 max-h-80 overflow-auto whitespace-pre-wrap rounded-xl border border-slate-800 bg-slate-900/90 p-3.5 text-xs leading-relaxed text-slate-200">
                {workflow.study_notes.markdown}
              </pre>
            )}

            {showReviewDetails && workflow.review_report && (
              <div className="mt-3 space-y-3 rounded-xl border border-slate-800 bg-slate-900/80 p-3.5 text-xs">
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                  {Object.entries(workflow.review_report.category_scores).map(([cat, score]) => (
                    <div
                      key={cat}
                      className="rounded-lg border border-slate-800 bg-slate-950/70 px-2.5 py-1.5"
                    >
                      <p className="capitalize text-[10px] text-slate-400">{cat}</p>
                      <p className="mt-0.5 font-mono font-semibold text-slate-100">{score}/20</p>
                    </div>
                  ))}
                </div>

                {workflow.review_report.strengths.length > 0 && (
                  <div>
                    <p className="font-semibold text-emerald-300">Strengths</p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-300">
                      {workflow.review_report.strengths.map((item, idx) => (
                        <li key={idx}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {workflow.review_report.weaknesses.length > 0 && (
                  <div>
                    <p className="font-semibold text-amber-300">Areas to Improve</p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-300">
                      {workflow.review_report.weaknesses.map((item, idx) => (
                        <li key={idx}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}

                <p className="text-[11px] text-slate-400">
                  {workflow.review_report.verification_disclaimer}
                </p>
              </div>
            )}
          </section>
        )}
      </div>
    </article>
  );
}
