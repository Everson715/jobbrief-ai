export type PrivacyMode = "ollama_local" | "cloud_structured_only";
export type ExportFormat = "json" | "sqlite";

export type SeniorityLevel =
  | "junior"
  | "mid"
  | "senior"
  | "staff"
  | "lead"
  | "principal";

export type WorkMode = "remote" | "hybrid" | "onsite";
export type ContractType = "CLT" | "PJ" | "Contractor" | "Full-Time";

export type JobUserStatus =
  | "new"
  | "reviewing"
  | "saved"
  | "applied"
  | "interview"
  | "offer"
  | "dismissed";

export type TaskStatus =
  | "queued"
  | "running"
  | "cancelling"
  | "cancelled"
  | "completed"
  | "failed"
  | "dead";

export interface CandidateSkills {
  core_skills: string[];
  secondary_skills: string[];
  learning_interests: string[];
  languages: string[];
}

export interface CandidatePreferences {
  target_roles: string[];
  seniority: SeniorityLevel;
  years_experience: number;
  work_modes: WorkMode[];
  timezones_or_regions: string[];
  contract_types: ContractType[];
  preferred_currency: string;
  min_salary: number | null;
  ideal_salary: number | null;
  company_stages: string[];
  domains_of_interest: string[];
  cultural_signals: string[];
}

export interface CandidateExclusions {
  blocked_companies: string[];
  deal_breaker_terms: string[];
  excluded_stacks: string[];
}

export interface ProfileResponse {
  id: string;
  version: number;
  name: string;
  preferred_currency: string;
  skills: CandidateSkills;
  preferences: CandidatePreferences;
  exclusions: CandidateExclusions;
  has_raw_resume: boolean;
  redact_pii_for_cloud: boolean;
  privacy_mode: PrivacyMode;
  updated_at: string;
}

export interface ProfileUpdateRequest {
  name: string;
  preferred_currency: string;
  skills: CandidateSkills;
  preferences: CandidatePreferences;
  exclusions: CandidateExclusions;
  raw_resume_text?: string | null;
  redact_pii_for_cloud: boolean;
}

export interface ImportResumeRequest {
  raw_resume_text: string;
  save_raw_resume: boolean;
}

export interface ImportResumeResponse {
  redacted_text: string;
  redactions: Record<string, number>;
  disclaimer: string;
  privacy_mode: PrivacyMode;
}

export interface CompanySummary {
  id: string;
  name: string;
  slug: string;
  canonical_domain: string | null;
}

export interface CompanyBriefingResponse {
  id: string;
  company_id: string;
  briefing_status: string;
  is_superseded: boolean;
  needs_refresh_on_next_view: boolean;
  briefing_json: Record<string, unknown>;
  verified_sources_json: Record<string, unknown>[];
  total_claims: number;
  verified_claims: number;
  citation_verification_rate: number;
  suspected_injection: boolean;
  model_used: string;
  prompt_version: string;
  generated_at: string;
  expires_at: string;
  is_expired: boolean;
}

export interface JobEvaluationSummary {
  id: string;
  fit_score: number;
  recommendation: string;
  profile_version: number;
  prompt_version: string;
  model_used: string;
  analysis_json: Record<string, unknown>;
  evaluated_at: string;
  is_stale: boolean;
}

export interface JobSourceResponse {
  id: string;
  source_id: string;
  external_id: string;
  source_url: string | null;
  collected_at: string;
}

export interface JobStatusHistoryResponse {
  id: string;
  from_status: string | null;
  to_status: string;
  note: string | null;
  changed_at: string;
}

export interface JobListItem {
  id: string;
  title: string;
  location_raw: string | null;
  remote_type: string;
  seniority: string | null;
  salary_raw: string | null;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string | null;
  salary_period: string | null;
  canonical_url: string | null;
  user_status: JobUserStatus;
  suspected_injection: boolean;
  is_active: boolean;
  posted_at: string | null;
  first_seen_at: string;
  last_seen_at: string;
  company: CompanySummary;
  evaluation: JobEvaluationSummary | null;
  briefing_status: string | null;
}

export interface JobListResponse {
  items: JobListItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface JobDetailResponse extends JobListItem {
  description_md: string;
  user_notes: string | null;
  injection_signals_json: string[];
  missed_runs_count: number;
  closed_at: string | null;
  sources: JobSourceResponse[];
  status_history: JobStatusHistoryResponse[];
  briefing: CompanyBriefingResponse | null;
}

export interface TaskResponse {
  id: string;
  input_type: string;
  input_url: string | null;
  input_metadata_json: Record<string, unknown>;
  job_id: string | null;
  status: TaskStatus;
  current_stage: string;
  attempts: number;
  max_attempts: number;
  error_code: string | null;
  error_message: string | null;
  worker_id: string | null;
  heartbeat_at: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface TaskListResponse {
  items: TaskResponse[];
  total: number;
  limit: number;
  offset: number;
}

// --- Sources & SearchRuns (Issue #17) ---

export interface SourceBoardResponse {
  id: string;
  ats_type: string;
  ats_token: string;
  board_url: string;
  is_active: boolean;
  is_tier2: boolean;
  tier2_opt_in_at: string | null;
  tier2_tos_version: string | null;
  last_success_at: string | null;
  created_at: string;
  company: CompanySummary;
}

export interface SourceListResponse {
  items: SourceBoardResponse[];
  total: number;
  limit: number;
  offset: number;
}

export interface SourceCreateRequest {
  company_name: string;
  company_domain?: string | null;
  ats_type: string;
  ats_token: string;
  board_url: string;
  is_active?: boolean;
  accept_tier2_tos?: boolean;
}

export interface SeedCatalogResponse {
  inserted_count: number;
  total_boards: number;
}

export interface RunSourceLogResponse {
  id: string;
  company_board_id: string | null;
  source_id: string;
  stage: string;
  status: string;
  raw_count: number;
  new_count: number;
  duplicate_count: number;
  error_message: string | null;
  started_at: string;
  duration_ms: number;
}

export interface SearchRunResponse {
  id: string;
  profile_id: string;
  profile_version: number;
  trigger_type: string;
  status: string;
  current_stage: string;
  attempts: number;
  max_attempts: number;
  worker_id: string | null;
  total_tokens_in: number;
  total_tokens_out: number;
  estimated_cost_usd: number;
  metrics_json: Record<string, unknown>;
  started_at: string;
  finished_at: string | null;
  source_logs: RunSourceLogResponse[];
}

export interface SearchRunListResponse {
  items: SearchRunResponse[];
  total: number;
  limit: number;
  offset: number;
}

export interface RunCostEstimateResponse {
  active_boards_count: number;
  estimated_raw_jobs: number;
  estimated_jobs_to_evaluate: number;
  estimated_briefings: number;
  llm_provider: string;
  fast_model: string;
  reasoning_model: string;
  estimated_tokens_in: number;
  estimated_tokens_out: number;
  estimated_cost_usd: number;
  fx_rates_updated_at: string;
  caps_applied: Record<string, number>;
}

export interface ScheduleConfig {
  enabled: boolean;
  interval_hours: number;
  max_jobs_to_evaluate: number | null;
  max_briefings: number | null;
  last_enqueued_at: string | null;
  next_run_at: string | null;
}
