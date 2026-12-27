"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  ArrowLeft,
  ArrowUpRight,
  BrainCircuit,
  CircleAlert,
  Clock3,
  Code2,
  FileCode2,
  GitCommitHorizontal,
  GitFork,
  LoaderCircle,
  Network,
  RefreshCw,
  Star,
  FlaskConical,
} from "lucide-react";
import DependencyGraph from "@/components/dependency-graph";
import FileTable from "@/components/file-table";
import ScoreBreakdown, { FindingsList } from "@/components/score-breakdown";
import {
  ApiError,
  getRepository,
  getRepositoryGraph,
  type GraphPayload,
  type RepositoryReport,
} from "@/lib/api";

function formatNumber(value: number) {
  return new Intl.NumberFormat().format(value || 0);
}
function formatDuration(value: number) {
  if (value < 1000) return `${Math.round(value)} ms`;
  return `${(value / 1000).toFixed(1)} s`;
}
function formatBytes(value: number) {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}
function formatDate(value: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
function scoreTone(score: number) {
  return score >= 80 ? "emerald" : score >= 60 ? "cyan" : score >= 40 ? "amber" : "rose";
}
const scoreStyles = {
  emerald: "border-emerald-300/20 bg-emerald-300/[0.06] text-emerald-300",
  cyan: "border-cyan-300/20 bg-cyan-300/[0.06] text-cyan-300",
  amber: "border-amber-300/20 bg-amber-300/[0.06] text-amber-300",
  rose: "border-rose-300/20 bg-rose-300/[0.06] text-rose-300",
} as const;

function Metric({
  icon: Icon,
  label,
  value,
  detail,
}: {
  icon: typeof Code2;
  label: string;
  value: string;
  detail?: string;
}) {
  return (
    <div className="rounded-xl border border-line bg-panel/60 p-4">
      <div className="flex items-center gap-2 text-xs text-slate-400">
        <Icon size={15} />
        {label}
      </div>
      <p className="mt-3 text-xl font-semibold tracking-tight text-white">{value}</p>
      {detail && <p className="mt-1 text-[11px] text-slate-400">{detail}</p>}
    </div>
  );
}

function SummaryPanel({ report }: { report: RepositoryReport }) {
  const summary = report.ai_summary;
  if (!summary)
    return (
      <div className="rounded-xl border border-dashed border-line bg-ink/30 p-8 text-center">
        <BrainCircuit size={24} className="mx-auto text-slate-400" />
        <h3 className="mt-3 text-sm font-medium text-slate-300">No grounded AI summary available</h3>
        <p className="mx-auto mt-2 max-w-lg text-xs leading-5 text-slate-400">
          This report still includes deterministic code metrics and findings. A summary will appear here
          when the backend has one grounded in the analyzed repository.
        </p>
      </div>
    );
  return (
    <div className="space-y-7">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-cyan-300/15 bg-cyan-300/[0.05] px-4 py-3">
        <div className="flex items-center gap-2 text-xs text-cyan-100">
          <BrainCircuit size={16} className="text-cyan-300" /> Grounded analysis{" "}
          <span className="rounded-full border border-cyan-300/20 px-2 py-0.5 font-mono text-[10px] text-cyan-300">
            {summary.model}
          </span>
        </div>
        <div className="text-xs text-slate-400">
          Grounded score <span className="font-semibold text-cyan-200">{summary.grounded_score}/100</span>
        </div>
      </div>
      <div>
        <p className="text-xs font-medium uppercase tracking-[0.18em] text-slate-400">Executive summary</p>
        <p className="mt-3 text-base leading-7 text-slate-300">{summary.executive_summary}</p>
      </div>
      <div>
        <p className="text-xs font-medium uppercase tracking-[0.18em] text-slate-400">
          Architecture overview
        </p>
        <p className="mt-3 text-sm leading-6 text-slate-400">{summary.architecture_overview}</p>
      </div>
      <div className="grid gap-8 md:grid-cols-2">
        <FindingsList title="Strengths" items={summary.strengths} />
        <FindingsList title="Risks" items={summary.risks} tone="risk" />
      </div>
      <div>
        <p className="mb-3 text-xs font-medium uppercase tracking-[0.18em] text-slate-400">
          Prioritized actions
        </p>
        <div className="space-y-3">
          {summary.prioritized_actions.length === 0 ? (
            <p className="text-sm text-slate-400">None reported.</p>
          ) : (
            summary.prioritized_actions.map((action, index) => (
              <div key={index} className="rounded-xl border border-line bg-ink/40 p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`rounded-full px-2 py-1 text-[10px] font-semibold uppercase tracking-wide ${action.priority === "high" ? "bg-rose-400/10 text-rose-300" : action.priority === "medium" ? "bg-amber-400/10 text-amber-300" : "bg-cyan-400/10 text-cyan-300"}`}
                  >
                    {action.priority} priority
                  </span>
                  <h4 className="text-sm font-medium text-white">{action.title}</h4>
                </div>
                <p className="mt-3 text-xs leading-5 text-slate-400">
                  <span className="text-slate-400">Evidence · </span>
                  {action.evidence}
                </p>
                <p className="mt-2 text-xs leading-5 text-slate-400">
                  <span className="text-slate-400">Why it matters · </span>
                  {action.why_it_matters}
                </p>
              </div>
            ))
          )}
        </div>
      </div>
      <div>
        <p className="mb-3 text-xs font-medium uppercase tracking-[0.18em] text-slate-400">
          Interview talking points
        </p>
        {summary.interview_talking_points.length === 0 ? (
          <p className="text-sm text-slate-400">None reported.</p>
        ) : (
          <ul className="grid gap-2 sm:grid-cols-2">
            {summary.interview_talking_points.map((point, index) => (
              <li
                key={index}
                className="rounded-lg border border-line bg-ink/30 px-3 py-2.5 text-sm leading-5 text-slate-400"
              >
                {point}
              </li>
            ))}
          </ul>
        )}
      </div>
      <p className="text-[11px] text-slate-400">Generated {formatDate(summary.generated_at)}</p>
    </div>
  );
}

export default function ReportDashboard({ repoId }: { repoId: string }) {
  const [report, setReport] = useState<RepositoryReport | null>(null);
  const [graph, setGraph] = useState<GraphPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [graphError, setGraphError] = useState<string | null>(null);

  const [refreshCount, setRefreshCount] = useState(0);
  function loadReport() {
    setLoading(true);
    setError(null);
    setGraph(null);
    setGraphError(null);
    setRefreshCount((count) => count + 1);
  }

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    async function load() {
      try {
        const nextReport = await getRepository(repoId, signal);
        if (signal.aborted) return;
        setReport(nextReport);
        if (nextReport.overall_score === null || nextReport.status !== "ready") return;
      } catch (caught) {
        if (!signal.aborted)
          setError(caught instanceof Error ? caught.message : "Could not load this repository report.");
        return;
      } finally {
        if (!signal.aborted) setLoading(false);
      }

      try {
        const nextGraph = await getRepositoryGraph(repoId, signal);
        if (!signal.aborted) setGraph(nextGraph);
      } catch (caught) {
        if (signal.aborted) return;
        setGraphError(
          caught instanceof ApiError && caught.status === 409
            ? "The dependency graph is not ready yet."
            : "Could not load the dependency graph.",
        );
      }
    }

    void load();
    return () => controller.abort();
  }, [repoId, refreshCount]);

  if (loading)
    return (
      <main className="flex min-h-screen items-center justify-center px-5">
        <div className="flex items-center gap-3 text-sm text-slate-400">
          <LoaderCircle size={18} className="animate-spin text-cyan-300" />
          Loading repository report…
        </div>
      </main>
    );
  if (error || !report)
    return (
      <main className="min-h-screen px-5 py-6 sm:px-8">
        <div className="mx-auto max-w-2xl pt-28 text-center">
          <CircleAlert size={28} className="mx-auto text-rose-300" />
          <h1 className="mt-4 text-xl font-semibold text-white">Report unavailable</h1>
          <p className="mt-2 text-sm text-slate-400">{error || "The repository could not be found."}</p>
          <div className="mt-6 flex justify-center gap-3">
            <button
              onClick={loadReport}
              className="inline-flex items-center gap-2 rounded-lg border border-line px-4 py-2 text-sm text-slate-300 hover:bg-panel"
            >
              <RefreshCw size={15} />
              Try again
            </button>
            <Link href="/" className="rounded-lg bg-cyan-300 px-4 py-2 text-sm font-semibold text-ink">
              Back home
            </Link>
          </div>
        </div>
      </main>
    );

  if (report.overall_score === null || report.status !== "ready") {
    const failed = report.status === "failed";
    return (
      <main className="mx-auto min-h-screen max-w-3xl px-5 py-10">
        <Link href="/" className="inline-flex items-center gap-2 text-sm text-slate-400 hover:text-white">
          <ArrowLeft size={16} /> All repositories
        </Link>
        <div className="mt-14 rounded-2xl border border-line bg-panel/60 p-6 [overflow-wrap:anywhere]">
          <h1 className="text-2xl font-semibold text-white">
            {report.owner}/{report.name}
          </h1>
          <p role="status" className="mt-3 text-sm leading-6 text-slate-300">
            {failed
              ? "Analysis failed. Return to the home page to try again."
              : "Analysis is still running. Refresh to check for the score, metrics, and dependency graph."}
          </p>
          {!failed && (
            <button
              onClick={loadReport}
              className="mt-5 inline-flex items-center gap-2 rounded-lg bg-cyan-300 px-4 py-2 text-sm font-semibold text-ink"
            >
              <RefreshCw size={14} /> Refresh
            </button>
          )}
        </div>
      </main>
    );
  }

  const tone = scoreTone(report.overall_score);
  const skipped = report.metrics.skipped_large_files;
  const skippedCount = Array.isArray(skipped) ? skipped.length : skipped;
  return (
    <main className="min-h-screen px-5 py-6 [overflow-wrap:anywhere] sm:px-8 lg:px-12">
      <div className="mx-auto max-w-7xl">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-line/80 pb-5">
          <Link href="/" className="inline-flex items-center gap-2 text-sm text-slate-400 hover:text-white">
            <ArrowLeft size={16} />
            All repositories
          </Link>
          <div className="flex items-center gap-3 text-xs text-slate-400">
            <span className="hidden sm:inline">Last analyzed {formatDate(report.analyzed_at)}</span>
            <button
              onClick={loadReport}
              className="inline-flex items-center gap-2 rounded-lg border border-line px-3 py-2 text-slate-400 hover:bg-panel hover:text-white"
            >
              <RefreshCw size={14} />
              Refresh
            </button>
          </div>
        </header>
        <section className="border-b border-line/80 py-10">
          <div className="flex flex-col justify-between gap-8 lg:flex-row lg:items-end">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
                <span className="rounded-full border border-line bg-panel px-2.5 py-1">
                  {report.status}
                </span>
                <span>{report.default_branch || "default branch"}</span>
                {report.stars > 0 && (
                  <span className="inline-flex items-center gap-1">
                    <Star size={13} />
                    {formatNumber(report.stars)}
                  </span>
                )}
              </div>
              <h1 className="mt-4 text-3xl font-semibold tracking-tight text-white sm:text-5xl">
                {report.owner}/{report.name}
              </h1>
              <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-slate-400">
                <a
                  href={report.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 text-cyan-300 hover:text-cyan-200"
                >
                  View on GitHub <ArrowUpRight size={14} />
                </a>
                <span className="inline-flex items-center gap-1.5">
                  <GitCommitHorizontal size={15} />
                  {report.commit_sha.slice(0, 7)}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <Code2 size={15} />
                  {report.primary_language || "Unknown language"}
                </span>
              </div>
            </div>
            <div
              className={`flex shrink-0 items-center gap-4 rounded-2xl border px-5 py-4 ${scoreStyles[tone]}`}
            >
              <div>
                <p className="text-xs uppercase tracking-[0.16em] text-slate-400">Readiness score</p>
                <p className="mt-1 text-4xl font-semibold">
                  {report.overall_score}
                  <span className="text-base font-normal text-slate-400"> / 100</span>
                </p>
              </div>
              <svg
                viewBox="0 0 40 40"
                aria-hidden="true"
                className="h-12 w-12 -rotate-90"
                fill="none"
                stroke="currentColor"
                strokeWidth="3"
              >
                <circle cx="20" cy="20" r="17" opacity="0.2" />
                <circle
                  cx="20"
                  cy="20"
                  r="17"
                  pathLength="100"
                  strokeDasharray={`${report.overall_score} 100`}
                />
              </svg>
            </div>
          </div>
        </section>
        <section className="grid gap-3 py-6 sm:grid-cols-2 lg:grid-cols-5">
          <Metric
            icon={Code2}
            label="Total NLOC"
            value={formatNumber(report.metrics.total_nloc)}
            detail={`${formatBytes(report.metrics.total_size_bytes)} analyzed`}
          />
          <Metric
            icon={GitFork}
            label="Functions"
            value={formatNumber(report.metrics.total_functions)}
            detail="Parsed functions"
          />
          <Metric
            icon={FileCode2}
            label="Source files"
            value={formatNumber(report.metrics.source_file_count)}
            detail={`${skippedCount} large files skipped`}
          />
          <Metric
            icon={FlaskConical}
            label="Test files"
            value={formatNumber(report.metrics.test_file_count)}
            detail="Identified by the analyzer"
          />
          <Metric
            icon={Clock3}
            label="Duration"
            value={formatDuration(report.metrics.duration_ms)}
            detail="Backend analysis"
          />
        </section>
        <section className="grid gap-6 py-6 lg:grid-cols-[minmax(0,0.82fr)_minmax(0,1.18fr)]">
          <div className="rounded-2xl border border-line bg-panel/60 p-5 sm:p-6">
            <div className="mb-6">
              <p className="text-xs font-medium uppercase tracking-[0.18em] text-cyan-300">
                Deterministic scorecard
              </p>
              <h2 className="mt-2 text-xl font-semibold text-white">What shaped the score</h2>
            </div>
            <ScoreBreakdown breakdown={report.score_breakdown} />
          </div>
          <div className="rounded-2xl border border-line bg-panel/60 p-5 sm:p-6">
            <div className="mb-6">
              <p className="text-xs font-medium uppercase tracking-[0.18em] text-cyan-300">
                Repository signals
              </p>
              <h2 className="mt-2 text-xl font-semibold text-white">Top fixes and findings</h2>
            </div>
            <div className="grid gap-7 sm:grid-cols-2">
              <FindingsList title="Top fixes" items={report.top_fixes} />
              <FindingsList title="Hotspots" items={report.hotspots} tone="risk" />
            </div>
            {report.all_findings.length > 0 && (
              <div className="mt-7 border-t border-line pt-5">
                <details>
                  <summary className="cursor-pointer text-sm font-medium text-slate-200">
                    All findings ({report.all_findings.length})
                  </summary>
                  <div className="mt-4">
                    <FindingsList title="Findings" items={report.all_findings} />
                  </div>
                </details>
              </div>
            )}
          </div>
        </section>
        <section className="py-6">
          <div className="mb-5 flex items-end justify-between gap-4">
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.18em] text-cyan-300">
                Grounded narrative
              </p>
              <h2 className="mt-2 text-2xl font-semibold text-white">AI summary</h2>
            </div>
            <span className="hidden text-xs text-slate-400 sm:inline">Backend-provided · read only</span>
          </div>
          <div className="rounded-2xl border border-line bg-panel/60 p-5 sm:p-6">
            <SummaryPanel report={report} />
          </div>
        </section>
        <section className="py-6">
          <div className="mb-5 flex items-end justify-between gap-4">
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.18em] text-cyan-300">
                Static dependency map
              </p>
              <h2 className="mt-2 text-2xl font-semibold text-white">Repository graph</h2>
            </div>
            <div className="hidden items-center gap-3 text-[11px] text-slate-400 sm:flex">
              <span className="inline-flex items-center gap-1.5">
                <i className="h-2 w-2 rounded-full bg-cyan-300" />
                source
              </span>
              <span className="inline-flex items-center gap-1.5">
                <i className="h-2 w-2 rounded-full bg-sky-300" />
                test
              </span>
              <span className="inline-flex items-center gap-1.5">
                <i className="h-2 w-2 rounded-full bg-rose-300" />
                cycle
              </span>
            </div>
          </div>
          {graph ? (
            <DependencyGraph graph={graph} />
          ) : graphError ? (
            <div className="flex min-h-[360px] items-center justify-center rounded-xl border border-dashed border-line bg-ink/30 text-center">
              <div>
                <Network size={22} className="mx-auto text-slate-400" />
                <p className="mt-3 text-sm text-slate-400">{graphError}</p>
                <p className="mt-1 text-xs text-slate-400">
                  Try refreshing after the backend finishes analysis.
                </p>
              </div>
            </div>
          ) : (
            <p role="status" className="py-8 text-center text-sm text-slate-400">
              Loading dependency graph…
            </p>
          )}
        </section>
        <section className="py-6 pb-14">
          <div className="mb-5 flex items-end justify-between gap-4">
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.18em] text-cyan-300">File evidence</p>
              <h2 className="mt-2 text-2xl font-semibold text-white">File metrics</h2>
            </div>
            <span className="text-xs text-slate-400">{report.files.length} analyzed files</span>
          </div>
          <div className="rounded-2xl border border-line bg-panel/60 p-5 sm:p-6">
            <FileTable files={report.files} />
          </div>
        </section>
        <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-line/80 py-6 text-xs text-slate-400">
          <span>RepoLens · report generated from the FastAPI analyzer</span>
          <span>Analyzed {formatDate(report.analyzed_at)}</span>
        </footer>
      </div>
    </main>
  );
}
