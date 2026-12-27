export type HealthResponse = { status: string };

export type RepositorySummary = {
  id: string;
  owner: string;
  name: string;
  url: string;
  commit_sha: string;
  primary_language: string | null;
  overall_score: number;
  has_ai_summary: boolean;
  analyzed_at: string | null;
};

export type AnalyzeResponse = { job_id: string | null; repo_id: string; cached: boolean };
export type AnalyzeProgress = { stage: string; percent: number; message: string; repo_id: string };

export type ScoreCategory = { name?: string; score: number; max_score: number; notes: string[] };
type Priority = "high" | "medium" | "low";
export type Finding = {
  title: string;
  detail: string;
  category: string;
  priority: Priority;
  target_path: string | null;
};
export type Hotspot = {
  name: string;
  path: string;
  start_line: number;
  end_line: number;
  complexity: number;
  nloc: number;
  parameter_count: number;
};
export type PrioritizedAction = {
  priority: Priority;
  title: string;
  evidence: string;
  why_it_matters: string;
};
export type AiSummary = {
  executive_summary: string;
  architecture_overview: string;
  strengths: string[];
  risks: string[];
  prioritized_actions: PrioritizedAction[];
  interview_talking_points: string[];
  model: string;
  grounded_score: number;
  generated_at: string;
};

export type RepoMetrics = {
  total_nloc: number;
  total_functions: number;
  source_file_count: number;
  test_file_count: number;
  total_size_bytes: number;
  skipped_large_files: string[] | number;
  duration_ms: number;
};

export type FileMetric = {
  id: string;
  path: string;
  language: string;
  loc: number;
  function_count: number;
  avg_complexity: number;
  max_complexity: number;
  has_tests_flag: boolean;
};

export type RepositoryReport = Omit<RepositorySummary, "has_ai_summary" | "overall_score"> & {
  overall_score: number | null;
  default_branch: string;
  stars: number;
  status: string;
  score_breakdown: Record<string, ScoreCategory>;
  top_fixes: Finding[];
  all_findings: Finding[];
  hotspots: Hotspot[];
  languages: Record<string, number>;
  flags: Record<string, unknown>;
  metrics: RepoMetrics;
  ai_summary: AiSummary | null;
  files: FileMetric[];
};

export type GraphNodeData = {
  label: string;
  path: string;
  language: string;
  loc: number;
  functionCount: number;
  avgComplexity: number;
  maxComplexity: number;
  fanIn: number;
  fanOut: number;
  isTest: boolean;
  inCycle: boolean;
};

export type GraphPayload = {
  nodes: Array<{ id: string; type: "fileNode"; position: { x: number; y: number }; data: GraphNodeData }>;
  edges: Array<{
    id: string;
    source: string;
    target: string;
    animated: boolean;
    data: { isCircular: boolean };
  }>;
  cycles: string[][];
};

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: string | { msg: string }[] };
      if (typeof body.detail === "string") detail = body.detail;
      else if (Array.isArray(body.detail)) detail = body.detail.map((item) => item.msg).join(" ") || detail;
    } catch {
      // Keep the status-based message when the API did not return JSON.
    }
    throw new ApiError(detail, response.status);
  }
  return response.json() as Promise<T>;
}

export function getHealth(signal?: AbortSignal) {
  return apiFetch<HealthResponse>("/api/health", { signal });
}

export function getRepositories(limit = 12, signal?: AbortSignal) {
  return apiFetch<RepositorySummary[]>(`/api/repos?limit=${limit}`, { signal });
}

export function analyzeRepository(repoUrl: string, signal?: AbortSignal) {
  return apiFetch<AnalyzeResponse>("/api/repos/analyze", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ repo_url: repoUrl }),
    signal,
  });
}

export function getRepository(repoId: string, signal?: AbortSignal) {
  return apiFetch<RepositoryReport>(`/api/repos/${encodeURIComponent(repoId)}`, { signal });
}

export function getRepositoryGraph(repoId: string, signal?: AbortSignal) {
  return apiFetch<GraphPayload>(`/api/repos/${encodeURIComponent(repoId)}/graph`, { signal });
}
