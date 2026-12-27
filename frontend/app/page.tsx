"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Activity,
  ArrowUpRight,
  CheckCircle2,
  CircleAlert,
  GitBranch,
  LoaderCircle,
  Radar,
  Search,
  Sparkles,
} from "lucide-react";
import {
  analyzeRepository,
  getHealth,
  getRepositories,
  type AnalyzeProgress,
  type RepositorySummary,
} from "@/lib/api";

const stages = ["queued", "cloning", "parsing", "graphing", "scoring", "summarizing", "saving", "ready"];

function formatDate(value: string | null) {
  if (!value) return "Not analyzed yet";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function scoreTone(score: number) {
  if (score >= 80) return "text-emerald-300";
  if (score >= 60) return "text-cyan-300";
  if (score >= 40) return "text-amber-300";
  return "text-rose-300";
}

export default function HomePage() {
  const router = useRouter();
  const requests = useRef<AbortController | null>(null);
  const [repoUrl, setRepoUrl] = useState("");
  const [health, setHealth] = useState<"loading" | "waking" | "ok" | "down">("loading");
  const [repos, setRepos] = useState<RepositorySummary[]>([]);
  const [reposLoading, setReposLoading] = useState(true);
  const [reposError, setReposError] = useState<string | null>(null);
  const [progress, setProgress] = useState<AnalyzeProgress | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);

  function loadRepositories() {
    const signal = requests.current?.signal;
    if (!signal || signal.aborted) return;
    setReposLoading(true);
    setReposError(null);
    getRepositories(12, signal)
      .then(
        (data) => {
          if (!signal.aborted) setRepos(data);
        },
        () => {
          if (!signal.aborted) setReposError("Could not load recent repositories.");
        },
      )
      .finally(() => {
        if (!signal.aborted) setReposLoading(false);
      });
  }

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    requests.current = controller;
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;

    async function checkHealthWithRetry(attempt = 0) {
      if (cancelled || signal.aborted) return;
      if (attempt >= 1) setHealth("waking");
      try {
        const data = await getHealth(signal);
        if (cancelled || signal.aborted) return;
        if (data.status === "ok") {
          setHealth("ok");
          return;
        }
      } catch {
        // Ignore transient cold-start failures until retries are exhausted
      }
      if (cancelled || signal.aborted) return;
      if (attempt < 5) {
        setHealth("waking");
        retryTimer = setTimeout(() => void checkHealthWithRetry(attempt + 1), 6000);
      } else {
        setHealth("down");
      }
    }

    void checkHealthWithRetry(0);
    loadRepositories();

    return () => {
      cancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
      controller.abort();
      eventSourceRef.current?.close();
      eventSourceRef.current = null;
    };
  }, []);

  function startProgressStream(jobId: string) {
    const source = new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/stream`);
    eventSourceRef.current = source;

    function closeStream() {
      source.close();
      eventSourceRef.current = null;
    }

    function fail(message: string) {
      if (eventSourceRef.current !== source) return;
      closeStream();
      setAnalyzing(false);
      setError(message);
    }

    source.addEventListener("progress", (event) => {
      if (eventSourceRef.current !== source) return;
      let data: AnalyzeProgress;
      try {
        data = JSON.parse(event.data);
      } catch {
        fail("Could not read the progress update. Please try again.");
        return;
      }
      if (data.stage === "failed") {
        fail(data.message || "Repository analysis failed.");
        return;
      }
      setProgress(data);
      if (data.stage === "ready") {
        closeStream();
        router.push(`/repos/${encodeURIComponent(data.repo_id)}`);
      }
    });
    source.onerror = () => fail("The progress stream disconnected. Check recent analyses or try again.");
  }

  async function handleAnalyze(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const signal = requests.current?.signal;
    if (analyzing || !signal || signal.aborted) return;
    setError(null);
    setProgress(null);
    const trimmedUrl = repoUrl.trim();
    if (!/^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/?$/.test(trimmedUrl)) {
      setError("Enter a public GitHub URL like https://github.com/owner/repository.");
      return;
    }
    setAnalyzing(true);
    try {
      const result = await analyzeRepository(trimmedUrl, signal);
      if (signal.aborted) return;
      if (result.cached) {
        router.push(`/repos/${encodeURIComponent(result.repo_id)}`);
        return;
      }
      if (!result.job_id) throw new Error("The API returned no analysis job. Please try again.");
      startProgressStream(result.job_id);
    } catch (caught) {
      if (signal.aborted) return;
      setAnalyzing(false);
      setError(caught instanceof Error ? caught.message : "Could not start repository analysis.");
    }
  }

  const progressStageIndex = progress ? stages.indexOf(progress.stage) : -1;

  return (
    <main className="min-h-screen px-5 py-6 sm:px-8 lg:px-12">
      <div className="mx-auto max-w-7xl">
        <header className="flex items-center justify-between gap-4 border-b border-line/80 pb-5">
          <Link
            href="/"
            className="flex items-center gap-3 text-sm font-semibold tracking-wide text-slate-100"
          >
            <span className="flex h-9 w-9 items-center justify-center rounded-xl border border-cyan-300/20 bg-cyan-300/10 text-cyan-300">
              <Radar size={19} />
            </span>
            RepoLens
          </Link>
          <div className="flex items-center gap-2 rounded-full border border-line bg-panel/80 px-3 py-1.5 text-xs text-slate-300">
            <span
              className={`h-2 w-2 rounded-full ${health === "ok" ? "bg-emerald-400" : health === "loading" || health === "waking" ? "animate-pulse bg-amber-400" : "bg-rose-400"}`}
            />
            {health === "ok"
              ? "API online"
              : health === "waking"
                ? "Waking analysis server (takes ~30–60s on first visit)..."
                : health === "loading"
                  ? "API checking"
                  : "API offline"}
          </div>
        </header>

        <section className="grid gap-12 pb-20 pt-20 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] lg:items-center lg:pt-28">
          <div>
            <div className="mb-6 inline-flex items-center gap-2 rounded-full border border-cyan-300/20 bg-cyan-300/10 px-3 py-1.5 text-xs font-medium text-cyan-200">
              <Sparkles size={14} /> Grounded repository intelligence
            </div>
            <h1 className="max-w-3xl text-4xl font-semibold leading-[1.08] tracking-tight text-white sm:text-6xl">
              See how ready a codebase really is.
            </h1>
            <p className="mt-6 max-w-2xl text-base leading-7 text-slate-400 sm:text-lg">
              Analyze a GitHub repository and get an evidence-backed view of architecture, maintainability,
              dependency risk, and the next fixes worth discussing.
            </p>

            <form onSubmit={handleAnalyze} className="mt-9 max-w-2xl">
              <div className="flex flex-col gap-2 rounded-2xl border border-line bg-panel/90 p-2 shadow-glow focus-within:border-cyan-300/60 sm:flex-row">
                <div className="flex min-w-0 flex-1 items-center gap-3 px-3">
                  <GitBranch size={18} className="shrink-0 text-slate-400" />
                  <input
                    aria-label="GitHub repository URL"
                    autoCapitalize="none"
                    spellCheck={false}
                    value={repoUrl}
                    onChange={(event) => setRepoUrl(event.target.value)}
                    disabled={analyzing}
                    placeholder="https://github.com/owner/repository"
                    className="min-w-0 flex-1 bg-transparent py-3 text-sm text-slate-100 outline-none placeholder:text-slate-400"
                  />
                </div>
                <button
                  type="submit"
                  disabled={analyzing}
                  className="inline-flex items-center justify-center gap-2 rounded-xl bg-cyan-300 px-5 py-3 text-sm font-semibold text-ink transition hover:bg-cyan-200 disabled:cursor-wait disabled:opacity-60"
                >
                  {analyzing ? <LoaderCircle size={17} className="animate-spin" /> : <Search size={17} />}{" "}
                  {analyzing ? "Analyzing" : "Analyze repo"}
                </button>
              </div>
              {error && (
                <div
                  role="alert"
                  className="mt-3 flex [overflow-wrap:anywhere] items-start gap-2 rounded-xl border border-rose-400/25 bg-rose-400/10 px-4 py-3 text-sm text-rose-200"
                >
                  <CircleAlert size={17} className="mt-0.5 shrink-0" />
                  {error}
                </div>
              )}
            </form>

            {progress && analyzing && (
              <div className="mt-5 min-w-0 max-w-2xl rounded-2xl border border-line bg-panel/70 p-4 [overflow-wrap:anywhere]">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <p className="text-sm font-medium text-white">{progress.message}</p>
                    <p className="mt-1 text-xs uppercase tracking-[0.18em] text-cyan-300">
                      {progress.stage}
                    </p>
                  </div>
                  <span className="text-sm font-semibold text-cyan-200">{progress.percent}%</span>
                </div>
                <div
                  role="progressbar"
                  aria-label={progress.stage}
                  aria-valuenow={progress.percent}
                  aria-valuetext={progress.message}
                  className="mt-4 h-1.5 overflow-hidden rounded-full bg-slate-800"
                >
                  <div
                    className="h-full rounded-full bg-cyan-300 transition-all duration-500"
                    style={{ width: `${Math.max(0, Math.min(100, progress.percent))}%` }}
                  />
                </div>
                <div className="mt-3 hidden justify-between gap-1 text-[11px] text-slate-400 sm:flex">
                  {stages.map((stage, index) => (
                    <span
                      key={stage}
                      className={index === progressStageIndex ? "font-semibold text-cyan-300" : ""}
                    >
                      {stage}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
          <div className="relative hidden min-h-[330px] lg:block">
            <div className="absolute inset-10 rounded-full bg-cyan-300/10 blur-3xl" />
            <div className="absolute right-3 top-4 w-72 rounded-2xl border border-line bg-panel/90 p-5 shadow-2xl">
              <div className="flex items-center justify-between">
                <span className="text-xs uppercase tracking-[0.18em] text-slate-400">Repository map</span>
                <Activity size={16} className="text-cyan-300" />
              </div>
              <div className="mt-7 grid grid-cols-3 gap-2">
                <div className="col-span-2 h-2 rounded-full bg-cyan-300/70" />
                <div className="h-2 rounded-full bg-sky-300/60" />
                <div className="h-2 rounded-full bg-slate-700" />
                <div className="col-span-2 h-2 rounded-full bg-cyan-300/30" />
                <div className="h-2 rounded-full bg-emerald-300/60" />
                <div className="h-2 rounded-full bg-sky-300/30" />
                <div className="col-span-2 h-2 rounded-full bg-slate-700" />
                <div className="h-2 rounded-full bg-cyan-300/50" />
              </div>
              <div className="mt-6 flex items-center gap-2 text-xs text-slate-400">
                <span className="h-1.5 w-1.5 rounded-full bg-cyan-300" />
                Source relationships from the analyzer
              </div>
            </div>
            <div className="absolute bottom-0 left-0 w-64 rounded-2xl border border-line bg-panel/90 p-5 shadow-2xl">
              <div className="mb-4 flex items-center gap-2 text-sm text-slate-300">
                <CheckCircle2 size={16} className="text-emerald-300" /> Evidence-backed workflow
              </div>
              <div className="space-y-3">
                <div className="flex items-center gap-3 text-xs text-slate-400">
                  <span className="h-1.5 w-1.5 rounded-full bg-cyan-300" />
                  Analyze repository
                </div>
                <div className="flex items-center gap-3 text-xs text-slate-400">
                  <span className="h-1.5 w-1.5 rounded-full bg-cyan-300" />
                  Inspect file metrics
                </div>
                <div className="flex items-center gap-3 text-xs text-slate-400">
                  <span className="h-1.5 w-1.5 rounded-full bg-cyan-300" />
                  Discuss next actions
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="border-t border-line/80 py-12">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.2em] text-cyan-300">
                Recent analyses
              </p>
              <h2 className="mt-2 text-2xl font-semibold text-white">Your repository radar</h2>
            </div>
            <p className="text-sm text-slate-400">Cached results load instantly.</p>
          </div>
          {reposLoading ? (
            <div className="mt-7 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <div className="h-40 animate-pulse rounded-2xl border border-line bg-panel/60" />
              <div className="h-40 animate-pulse rounded-2xl border border-line bg-panel/60" />
              <div className="h-40 animate-pulse rounded-2xl border border-line bg-panel/60" />
            </div>
          ) : reposError ? (
            <div className="mt-7 rounded-2xl border border-rose-400/20 bg-rose-400/5 flex flex-wrap items-center justify-between gap-4 p-5 text-sm text-rose-200">
              {reposError}
              <button
                onClick={loadRepositories}
                className="rounded-lg border border-rose-300/30 px-3 py-2 hover:bg-rose-300/10"
              >
                Retry
              </button>
            </div>
          ) : repos.length === 0 ? (
            <div className="mt-7 rounded-2xl border border-dashed border-line bg-panel/40 p-10 text-center">
              <p className="text-sm text-slate-400">No analyzed repositories yet.</p>
              <p className="mt-1 text-xs text-slate-400">
                Paste a GitHub URL above to create the first report.
              </p>
            </div>
          ) : (
            <div className="mt-7 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {repos.map((repo) => (
                <Link
                  href={`/repos/${repo.id}`}
                  key={repo.id}
                  className="group min-w-0 [overflow-wrap:anywhere] rounded-2xl border border-line bg-panel/60 p-5 transition hover:-translate-y-0.5 hover:border-cyan-300/30 hover:bg-panel"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <p className="text-base font-medium text-white">
                        {repo.owner}/{repo.name}
                      </p>
                      <p className="mt-1 text-xs text-slate-400">{formatDate(repo.analyzed_at)}</p>
                    </div>
                    <ArrowUpRight
                      size={17}
                      className="text-slate-400 transition group-hover:text-cyan-300"
                    />
                  </div>
                  <div className="mt-8 flex items-center justify-between border-t border-line/70 pt-4 text-xs">
                    <span className="rounded-full border border-line px-2.5 py-1 text-slate-400">
                      {repo.primary_language || "Unknown language"}
                    </span>
                    <span className={`text-lg font-semibold ${scoreTone(repo.overall_score)}`}>
                      {repo.overall_score}
                      <span className="text-xs font-normal text-slate-400"> / 100</span>
                    </span>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </section>
        <footer className="border-t border-line/80 py-6 text-xs text-slate-400">
          RepoLens · Code metrics and grounded repository summaries.
        </footer>
      </div>
    </main>
  );
}
