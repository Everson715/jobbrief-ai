import type {
  ExportFormat,
  ImportResumeRequest,
  ImportResumeResponse,
  JobDetailResponse,
  JobListResponse,
  JobStatusHistoryResponse,
  JobUserStatus,
  ProfileResponse,
  ProfileUpdateRequest,
  RunCostEstimateResponse,
  ScheduleConfig,
  SearchRunListResponse,
  SearchRunResponse,
  SeedCatalogResponse,
  SourceBoardResponse,
  SourceCreateRequest,
  SourceListResponse,
  TaskListResponse,
  TaskResponse,
} from "./types";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000/api/v1";

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);

  if (["POST", "PUT", "PATCH"].includes(method) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    method,
    headers,
  });

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const data = (await response.json()) as { detail?: unknown };
      if (typeof data?.detail === "string") {
        detail = data.detail;
      } else if (data?.detail !== undefined) {
        detail = JSON.stringify(data.detail);
      }
    } catch {
      // Ignore JSON parse errors on error bodies
    }
    throw new ApiError(response.status, detail);
  }

  return (await response.json()) as T;
}

export async function getProfile(): Promise<ProfileResponse | null> {
  try {
    return await apiFetch<ProfileResponse>("/profile");
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      return null;
    }
    throw err;
  }
}

export async function upsertProfile(
  payload: ProfileUpdateRequest,
): Promise<ProfileResponse> {
  return apiFetch<ProfileResponse>("/profile", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function importResume(
  payload: ImportResumeRequest,
): Promise<ImportResumeResponse> {
  return apiFetch<ImportResumeResponse>("/profile/import-resume", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function downloadBackup(format: ExportFormat): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/export`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ format }),
  });

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const data = (await response.json()) as { detail?: string };
      if (data?.detail) {
        detail = data.detail;
      }
    } catch {
      // Ignore JSON parse errors
    }
    throw new ApiError(response.status, detail);
  }

  const blob = await response.blob();
  const filename = format === "sqlite" ? "jobbrief-backup.db" : "jobbrief-backup.json";
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

// --- Jobs ---

export interface JobListFilters {
  min_score?: number;
  source?: string;
  remote_type?: string;
  user_status?: string;
  is_active?: boolean;
  salary_min?: number;
  stale_evaluation?: boolean;
  suspected_injection?: boolean;
  limit?: number;
  offset?: number;
}

export async function listJobs(
  filters: JobListFilters = {},
): Promise<JobListResponse> {
  const params = new URLSearchParams();
  if (filters.min_score !== undefined) {
    params.set("min_score", String(filters.min_score));
  }
  if (filters.source) params.set("source", filters.source);
  if (filters.remote_type) params.set("remote_type", filters.remote_type);
  if (filters.user_status) params.set("user_status", filters.user_status);
  if (filters.is_active !== undefined) {
    params.set("is_active", String(filters.is_active));
  }
  if (filters.salary_min !== undefined) {
    params.set("salary_min", String(filters.salary_min));
  }
  if (filters.stale_evaluation !== undefined) {
    params.set("stale_evaluation", String(filters.stale_evaluation));
  }
  if (filters.suspected_injection !== undefined) {
    params.set("suspected_injection", String(filters.suspected_injection));
  }
  if (filters.limit !== undefined) params.set("limit", String(filters.limit));
  if (filters.offset !== undefined) params.set("offset", String(filters.offset));

  const qs = params.toString();
  return apiFetch<JobListResponse>(`/jobs${qs ? `?${qs}` : ""}`);
}

export async function getJobDetail(jobId: string): Promise<JobDetailResponse> {
  return apiFetch<JobDetailResponse>(`/jobs/${encodeURIComponent(jobId)}`);
}

export interface UpdateJobStatusPayload {
  user_status: JobUserStatus;
  note?: string | null;
  user_notes?: string | null;
}

export interface UpdateJobStatusResponse {
  job_id: string;
  user_status: JobUserStatus;
  user_notes: string | null;
  history_entry: JobStatusHistoryResponse;
}

export async function updateJobStatus(
  jobId: string,
  payload: UpdateJobStatusPayload,
): Promise<UpdateJobStatusResponse> {
  return apiFetch<UpdateJobStatusResponse>(
    `/jobs/${encodeURIComponent(jobId)}/status`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export async function reEvaluateJob(jobId: string): Promise<TaskResponse> {
  return apiFetch<TaskResponse>(
    `/jobs/${encodeURIComponent(jobId)}/re-evaluate`,
    {
      method: "POST",
      body: JSON.stringify({}),
    },
  );
}

export async function refreshCompanyBriefing(
  companyId: string,
): Promise<TaskResponse> {
  return apiFetch<TaskResponse>(
    `/companies/${encodeURIComponent(companyId)}/briefing/refresh`,
    {
      method: "POST",
      body: JSON.stringify({}),
    },
  );
}

export interface ImportUrlPayload {
  url: string;
  company_name?: string | null;
  company_domain?: string | null;
}

export async function importJobByUrl(
  payload: ImportUrlPayload,
): Promise<TaskResponse> {
  return apiFetch<TaskResponse>("/jobs/import-url", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export interface ImportTextPayload {
  text: string;
  title?: string | null;
  company_name?: string | null;
  company_domain?: string | null;
  source_url?: string | null;
}

export async function importJobByText(
  payload: ImportTextPayload,
): Promise<TaskResponse> {
  return apiFetch<TaskResponse>("/jobs/import-text", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// --- Tasks ---

export async function listTasks(
  statuses?: string[],
): Promise<TaskListResponse> {
  const qs =
    statuses && statuses.length > 0
      ? `?status=${encodeURIComponent(statuses.join(","))}`
      : "";
  return apiFetch<TaskListResponse>(`/tasks${qs}`);
}

export async function getTask(taskId: string): Promise<TaskResponse> {
  return apiFetch<TaskResponse>(`/tasks/${encodeURIComponent(taskId)}`);
}

export async function cancelTask(taskId: string): Promise<TaskResponse> {
  return apiFetch<TaskResponse>(
    `/tasks/${encodeURIComponent(taskId)}/cancel`,
    {
      method: "POST",
      body: JSON.stringify({}),
    },
  );
}

// --- Sources (Issue #17) ---

export async function listSources(): Promise<SourceListResponse> {
  return apiFetch<SourceListResponse>("/sources?limit=200");
}

export async function createSource(
  payload: SourceCreateRequest,
): Promise<SourceBoardResponse> {
  return apiFetch<SourceBoardResponse>("/sources", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function seedCatalogSources(
  regions?: string[],
): Promise<SeedCatalogResponse> {
  return apiFetch<SeedCatalogResponse>("/sources/seed-catalog", {
    method: "POST",
    body: JSON.stringify(regions ? { regions } : {}),
  });
}

export async function updateSource(
  sourceId: string,
  payload: { is_active?: boolean; accept_tier2_tos?: boolean },
): Promise<SourceBoardResponse> {
  return apiFetch<SourceBoardResponse>(
    `/sources/${encodeURIComponent(sourceId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export async function deleteSource(sourceId: string): Promise<void> {
  const response = await fetch(
    `${API_BASE_URL}/sources/${encodeURIComponent(sourceId)}`,
    { method: "DELETE" },
  );
  if (!response.ok) {
    throw new ApiError(response.status, `HTTP ${response.status}`);
  }
}

// --- Search Runs & Schedule (Issue #17) ---

export async function listRuns(): Promise<SearchRunListResponse> {
  return apiFetch<SearchRunListResponse>("/runs?limit=50");
}

export async function createRun(payload?: {
  max_jobs_to_evaluate?: number | null;
  max_briefings?: number | null;
}): Promise<SearchRunResponse> {
  return apiFetch<SearchRunResponse>("/runs", {
    method: "POST",
    body: JSON.stringify(payload ?? {}),
  });
}

export async function cancelRun(runId: string): Promise<void> {
  await apiFetch(`/runs/${encodeURIComponent(runId)}/cancel`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export async function estimateRunCost(payload?: {
  include_catalog_boards?: boolean;
}): Promise<RunCostEstimateResponse> {
  return apiFetch<RunCostEstimateResponse>("/runs/estimate", {
    method: "POST",
    body: JSON.stringify(payload ?? {}),
  });
}

export async function getSchedule(): Promise<ScheduleConfig> {
  return apiFetch<ScheduleConfig>("/runs/schedule");
}

export async function updateSchedule(
  payload: ScheduleConfig,
): Promise<ScheduleConfig> {
  return apiFetch<ScheduleConfig>("/runs/schedule", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}
