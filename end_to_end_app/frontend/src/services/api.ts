import type {
  AdminAuditListResponse,
  AdminDashboardResponse,
  AdminStaffItem,
  AdminStaffListResponse,
  StaffAccessRequestItem,
  StaffAccessRequestListResponse,
  SystemSettingsResponse,
} from "../types/admin";
import type {
  AuthUser,
  ChangePasswordPayload,
  LoginPayload,
  RegisterRequestPayload,
  RegisterResponse,
} from "../types/auth";
import type {
  AssessmentListResponse,
  AssessmentPreparationResponse,
  AssessmentRecord,
  AssessmentReportListResponse,
  AssessmentReportRecord,
  AssessmentResultResponse,
  ClinicalDashboardResponse,
  ExplanationAvailabilityResponse,
  ObservationCatalogItem,
  ObservationListResponse,
  ObservationRecord,
  OperationalAnalyticsResponse,
  HistoryResponse,
  PatientListResponse,
  PatientRecord,
  PatientSummaryResponse,
  PatientTrendsResponse,
  PreviousObservationsResponse,
  ResearchModelStatusResponse,
  ResearchPredictionResultResponse,
  ResearchReadinessResponse,
  SyntheticSex,
  UserSettingsResponse,
  WorklistCapacity,
  WorklistItem,
  WorklistListResponse,
  WorklistReviewStatus,
  WorklistSummaryResponse,
} from "../types/clinical";
import type { HealthResponse } from "../types/health";

export interface DatabaseReadinessResponse {
  status: "ready" | "unavailable";
  database: "connected" | "unavailable";
  schema_ready: boolean;
  detail: string;
}

export class ApiClientError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

function getCookie(name: string): string | null {
  const prefix = `${name}=`;
  const parts = document.cookie.split(";");
  for (const part of parts) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

async function request<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const method = (options.method ?? "GET").toUpperCase();
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    const csrf = getCookie("jatayuu_csrf_token");
    if (csrf) {
      headers.set("X-CSRF-Token", csrf);
    }
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      method,
      headers,
      credentials: "include",
    });
  } catch {
    throw new ApiClientError(
      0,
      "BACKEND_UNREACHABLE",
      "Unable to reach the Jatayuu – CKD backend service."
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get("content-type") ?? "";
  const isJson = contentType.includes("application/json");
  const payload = isJson ? await response.json() : null;

  if (!response.ok) {
    const errObj = payload?.error;
    throw new ApiClientError(
      response.status,
      errObj?.code ?? `HTTP_${response.status}`,
      errObj?.message ?? `Request failed (${response.status}).`
    );
  }

  return payload as T;
}

export function getHealth(): Promise<HealthResponse> {
  return request<HealthResponse>("/api/v1/health");
}

export function getDatabaseReadiness(): Promise<DatabaseReadinessResponse> {
  return request<DatabaseReadinessResponse>("/api/v1/health/db");
}

export function registerStaff(
  payload: RegisterRequestPayload
): Promise<RegisterResponse> {
  return request<RegisterResponse>("/api/v1/auth/register", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function login(payload: LoginPayload): Promise<AuthUser> {
  return request<AuthUser>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function logout(): Promise<{ message: string }> {
  return request<{ message: string }>("/api/v1/auth/logout", {
    method: "POST",
  });
}

export function getMe(): Promise<AuthUser> {
  return request<AuthUser>("/api/v1/auth/me");
}

export function changePassword(
  payload: ChangePasswordPayload
): Promise<{ message: string }> {
  return request<{ message: string }>("/api/v1/auth/change-password", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getAdminDashboard(): Promise<AdminDashboardResponse> {
  return request<AdminDashboardResponse>("/api/v1/admin/dashboard");
}

export function getAdminStaff(params?: {
  search?: string;
  status?: string;
}): Promise<AdminStaffListResponse> {
  const qs = new URLSearchParams();
  if (params?.search) qs.set("search", params.search);
  if (params?.status) qs.set("status", params.status);
  const query = qs.toString();
  return request<AdminStaffListResponse>(
    `/api/v1/admin/staff${query ? `?${query}` : ""}`
  );
}

export function getAdminStaffRequests(
  status?: string
): Promise<StaffAccessRequestListResponse> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return request<StaffAccessRequestListResponse>(
    `/api/v1/admin/staff/requests${query}`
  );
}

export function approveStaffRequest(
  requestId: string
): Promise<StaffAccessRequestItem> {
  return request<StaffAccessRequestItem>(
    `/api/v1/admin/staff/requests/${encodeURIComponent(requestId)}/approve`,
    { method: "POST" }
  );
}

export function rejectStaffRequest(
  requestId: string,
  reason?: string
): Promise<StaffAccessRequestItem> {
  return request<StaffAccessRequestItem>(
    `/api/v1/admin/staff/requests/${encodeURIComponent(requestId)}/reject`,
    {
      method: "POST",
      body: JSON.stringify({ reason: reason || null }),
    }
  );
}

export function disableStaffUser(userId: string): Promise<AdminStaffItem> {
  return request<AdminStaffItem>(
    `/api/v1/admin/staff/${encodeURIComponent(userId)}/disable`,
    { method: "POST" }
  );
}

export function enableStaffUser(userId: string): Promise<AdminStaffItem> {
  return request<AdminStaffItem>(
    `/api/v1/admin/staff/${encodeURIComponent(userId)}/enable`,
    { method: "POST" }
  );
}

export function archiveStaffUser(userId: string): Promise<AdminStaffItem> {
  return request<AdminStaffItem>(
    `/api/v1/admin/staff/${encodeURIComponent(userId)}/archive`,
    { method: "POST" }
  );
}

export function getAdminSettings(): Promise<SystemSettingsResponse> {
  return request<SystemSettingsResponse>("/api/v1/admin/settings");
}

export function updateAdminInactivityPolicy(
  inactivityReviewDays: 30 | 60 | 90 | 180
): Promise<SystemSettingsResponse> {
  return request<SystemSettingsResponse>("/api/v1/admin/settings", {
    method: "PATCH",
    body: JSON.stringify({ inactivity_review_days: inactivityReviewDays }),
  });
}

export function getAdminAudit(params?: {
  outcome?: string;
}): Promise<AdminAuditListResponse> {
  const qs = new URLSearchParams();
  if (params?.outcome) qs.set("outcome", params.outcome);
  const query = qs.toString();
  return request<AdminAuditListResponse>(
    `/api/v1/admin/audit${query ? `?${query}` : ""}`
  );
}

// --- Clinical Workflows (Package 3) ---

export function getClinicalDashboard(): Promise<ClinicalDashboardResponse> {
  return request<ClinicalDashboardResponse>("/api/v1/clinical/dashboard");
}

export function getObservationCatalog(): Promise<ObservationCatalogItem[]> {
  return request<ObservationCatalogItem[]>("/api/v1/clinical/observation-catalog");
}

export function getPatients(params?: {
  search?: string;
  status?: "active" | "inactive" | "review_required" | "archived" | "incomplete" | "all";
  limit?: number;
  offset?: number;
}): Promise<PatientListResponse> {
  const qs = new URLSearchParams();
  if (params?.search) qs.set("search", params.search);
  if (params?.status) qs.set("status", params.status);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const query = qs.toString();
  return request<PatientListResponse>(`/api/v1/patients${query ? `?${query}` : ""}`);
}

export function createPatient(payload: {
  patient_code?: string;
  display_name: string;
  synthetic_age_years: number;
  synthetic_sex: SyntheticSex;
  diabetes_history?: HistoryResponse;
  hypertension_history?: HistoryResponse;
  registration_mode?: "COMPLETE" | "INCOMPLETE";
  observed_at?: string;
  observations?: Array<{
    observation_type: string;
    numeric_value: number | null;
    is_missing?: boolean;
    unit: string;
  }>;
}): Promise<PatientRecord> {
  return request<PatientRecord>("/api/v1/patients", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function completePatientRegistration(
  patientId: string,
  payload: {
    display_name?: string;
    synthetic_age_years?: number;
    synthetic_sex?: SyntheticSex;
    diabetes_history?: HistoryResponse;
    hypertension_history?: HistoryResponse;
    observed_at?: string;
    observations?: Array<{
      observation_type: string;
      numeric_value: number | null;
      is_missing?: boolean;
      unit: string;
    }>;
  }
): Promise<PatientRecord> {
  return request<PatientRecord>(
    `/api/v1/patients/${encodeURIComponent(patientId)}/complete-registration`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    }
  );
}

export function updatePatientStatus(
  patientId: string,
  payload: {
    action: "mark_inactive" | "reactivate" | "confirm_monitoring" | "archive" | "restore";
    reason?: string;
  }
): Promise<PatientRecord> {
  return request<PatientRecord>(
    `/api/v1/patients/${encodeURIComponent(patientId)}/status`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export function getPatient(patientId: string): Promise<PatientRecord> {
  return request<PatientRecord>(`/api/v1/patients/${encodeURIComponent(patientId)}`);
}

export function updatePatient(
  patientId: string,
  payload: {
    display_name?: string;
    synthetic_age_years?: number | null;
    synthetic_sex?: SyntheticSex | null;
  }
): Promise<PatientRecord> {
  return request<PatientRecord>(
    `/api/v1/patients/${encodeURIComponent(patientId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    }
  );
}

export function getPatientSummary(
  patientId: string
): Promise<PatientSummaryResponse> {
  return request<PatientSummaryResponse>(
    `/api/v1/patients/${encodeURIComponent(patientId)}/summary`
  );
}

export function archivePatient(patientId: string): Promise<PatientRecord> {
  return request<PatientRecord>(
    `/api/v1/patients/${encodeURIComponent(patientId)}/archive`,
    { method: "POST" }
  );
}

export function restorePatient(patientId: string): Promise<PatientRecord> {
  return request<PatientRecord>(
    `/api/v1/patients/${encodeURIComponent(patientId)}/restore`,
    { method: "POST" }
  );
}

export function getPatientObservations(
  patientId: string,
  params?: {
    observation_type?: string;
    date_from?: string;
    date_to?: string;
  }
): Promise<ObservationListResponse> {
  const qs = new URLSearchParams();
  if (params?.observation_type) qs.set("observation_type", params.observation_type);
  if (params?.date_from) qs.set("date_from", params.date_from);
  if (params?.date_to) qs.set("date_to", params.date_to);
  const query = qs.toString();
  return request<ObservationListResponse>(
    `/api/v1/patients/${encodeURIComponent(patientId)}/observations${query ? `?${query}` : ""}`
  );
}

export function createPatientObservation(
  patientId: string,
  payload: {
    observation_type: string;
    observed_at: string;
    numeric_value: number | null;
    is_missing: boolean;
    unit: string;
  }
): Promise<ObservationRecord> {
  return request<ObservationRecord>(
    `/api/v1/patients/${encodeURIComponent(patientId)}/observations`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export function createPatientObservationsBulk(
  patientId: string,
  payload: {
    observed_at: string;
    entries: Array<{
      observation_type: string;
      numeric_value: number | null;
      is_missing: boolean;
      unit: string;
    }>;
  }
): Promise<ObservationRecord[]> {
  return request<ObservationRecord[]>(
    `/api/v1/patients/${encodeURIComponent(patientId)}/observations/bulk`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export function getPatientPreviousObservations(
  patientId: string,
  asOf?: string,
  signal?: AbortSignal
): Promise<PreviousObservationsResponse> {
  const qs = new URLSearchParams();
  if (asOf) qs.set("as_of", asOf);
  const query = qs.toString();
  return request<PreviousObservationsResponse>(
    `/api/v1/patients/${encodeURIComponent(patientId)}/previous-observations${query ? `?${query}` : ""}`,
    { signal }
  );
}

export function getPatientTrends(
  patientId: string,
  params?: {
    observation_type?: string;
    date_from?: string;
    date_to?: string;
  }
): Promise<PatientTrendsResponse> {
  const qs = new URLSearchParams();
  if (params?.observation_type) qs.set("observation_type", params.observation_type);
  if (params?.date_from) qs.set("date_from", params.date_from);
  if (params?.date_to) qs.set("date_to", params.date_to);
  const query = qs.toString();
  return request<PatientTrendsResponse>(
    `/api/v1/patients/${encodeURIComponent(patientId)}/trends${query ? `?${query}` : ""}`
  );
}

export function getResearchModelStatus(): Promise<ResearchModelStatusResponse> {
  return request<ResearchModelStatusResponse>("/api/v1/models/research");
}

export function getAssessmentResearchReadiness(
  assessmentId: string
): Promise<ResearchReadinessResponse> {
  return request<ResearchReadinessResponse>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/research-readiness`
  );
}

export function runAssessmentResearchPrediction(
  assessmentId: string,
  payload?: {
    urine_albumin_ug_ml?: number;
    urine_creatinine_mg_dl?: number;
    month?: 0 | 6 | 12;
    egfr_change_from_baseline?: number;
  }
): Promise<ResearchPredictionResultResponse> {
  return request<ResearchPredictionResultResponse>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/research-predict`,
    {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    }
  );
}

export function getPatientAssessmentPreparation(
  patientId: string,
  cutoffAt?: string,
  signal?: AbortSignal
): Promise<AssessmentPreparationResponse> {
  const qs = new URLSearchParams();
  if (cutoffAt) qs.set("cutoff_at", cutoffAt);
  const query = qs.toString();
  return request<AssessmentPreparationResponse>(
    `/api/v1/patients/${encodeURIComponent(patientId)}/assessment-preparation${query ? `?${query}` : ""}`,
    { signal }
  );
}

export function createAssessment(payload: {
  patient_id: string;
  assessment_cutoff_at: string;
  clinical_notes?: string | null;
  selected_observation_ids: string[];
  expected_source_digest?: string;
}): Promise<AssessmentRecord> {
  return request<AssessmentRecord>("/api/v1/assessments", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getAssessments(params?: {
  patient_id?: string;
  status?: string;
  archived?: "exclude" | "only" | "all";
  limit?: number;
  offset?: number;
}): Promise<AssessmentListResponse> {
  const qs = new URLSearchParams();
  if (params?.patient_id) qs.set("patient_id", params.patient_id);
  if (params?.status) qs.set("status", params.status);
  if (params?.archived) qs.set("archived", params.archived);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const query = qs.toString();
  return request<AssessmentListResponse>(
    `/api/v1/assessments${query ? `?${query}` : ""}`
  );
}

export function getAssessment(assessmentId: string): Promise<AssessmentRecord> {
  return request<AssessmentRecord>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}`
  );
}

export function updateAssessment(
  assessmentId: string,
  payload: {
    assessment_cutoff_at?: string;
    clinical_notes?: string | null;
    selected_observation_ids?: string[];
    expected_source_digest?: string;
  }
): Promise<AssessmentRecord> {
  return request<AssessmentRecord>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    }
  );
}

export function validateAssessment(
  assessmentId: string
): Promise<AssessmentRecord> {
  return request<AssessmentRecord>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/validate`,
    { method: "POST" }
  );
}

export function submitAssessment(
  assessmentId: string
): Promise<AssessmentRecord> {
  return request<AssessmentRecord>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/submit`,
    { method: "POST" }
  );
}

export function cancelAssessment(
  assessmentId: string
): Promise<AssessmentRecord> {
  return request<AssessmentRecord>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/cancel`,
    { method: "POST" }
  );
}

export function archiveAssessment(
  assessmentId: string
): Promise<AssessmentRecord> {
  return request<AssessmentRecord>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/archive`,
    { method: "POST" }
  );
}

export function restoreAssessment(
  assessmentId: string
): Promise<AssessmentRecord> {
  return request<AssessmentRecord>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/restore`,
    { method: "POST" }
  );
}

// --- Assessment Results, Explanations & Reports (Package 4) ---

export function getAssessmentResults(
  assessmentId: string
): Promise<AssessmentResultResponse> {
  return request<AssessmentResultResponse>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/results`
  );
}

export function getAssessmentExplanations(
  assessmentId: string
): Promise<ExplanationAvailabilityResponse> {
  return request<ExplanationAvailabilityResponse>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/explanations`
  );
}

export function generateAssessmentReport(
  assessmentId: string
): Promise<AssessmentReportRecord> {
  return request<AssessmentReportRecord>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/reports`,
    {
      method: "POST",
      body: JSON.stringify({ report_type: "SYNTHETIC_ASSESSMENT_SUMMARY" }),
    }
  );
}

export function getReports(params?: {
  search?: string;
  status?: string;
  archived?: "exclude" | "only" | "all";
  limit?: number;
  offset?: number;
}): Promise<AssessmentReportListResponse> {
  const qs = new URLSearchParams();
  if (params?.search) qs.set("search", params.search);
  if (params?.status) qs.set("status", params.status);
  if (params?.archived) qs.set("archived", params.archived);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const query = qs.toString();
  return request<AssessmentReportListResponse>(
    `/api/v1/reports${query ? `?${query}` : ""}`
  );
}

export function archiveReport(reportId: string): Promise<AssessmentReportRecord> {
  return request<AssessmentReportRecord>(
    `/api/v1/reports/${encodeURIComponent(reportId)}/archive`,
    { method: "POST" }
  );
}

export function restoreReport(reportId: string): Promise<AssessmentReportRecord> {
  return request<AssessmentReportRecord>(
    `/api/v1/reports/${encodeURIComponent(reportId)}/restore`,
    { method: "POST" }
  );
}

export function getReportMetadata(
  reportId: string
): Promise<AssessmentReportRecord> {
  return request<AssessmentReportRecord>(
    `/api/v1/reports/${encodeURIComponent(reportId)}`
  );
}

export async function fetchReportPdfBlob(
  reportId: string,
  mode: "preview" | "download"
): Promise<{ blob: Blob; filename: string }> {
  let response: Response;
  try {
    response = await fetch(
      `${API_BASE_URL}/api/v1/reports/${encodeURIComponent(reportId)}/${mode}`,
      {
        method: "GET",
        credentials: "include",
      }
    );
  } catch {
    throw new ApiClientError(
      0,
      "BACKEND_UNREACHABLE",
      "Unable to reach the Jatayuu – CKD backend service."
    );
  }

  if (!response.ok) {
    let payload: { error?: { code?: string; message?: string } } | null = null;
    try {
      payload = await response.json();
    } catch {
      // non-JSON error body
    }
    throw new ApiClientError(
      response.status,
      payload?.error?.code ?? `HTTP_${response.status}`,
      payload?.error?.message ?? `Failed to retrieve report (${response.status}).`
    );
  }

  const disposition = response.headers.get("content-disposition") ?? "";
  const match = /filename="([^"]+)"/.exec(disposition);
  const filename = match?.[1] ?? `jatayuu-assessment-report-${reportId.slice(0, 8)}.pdf`;
  const blob = await response.blob();
  return { blob, filename };
}

// --- Worklists, Capacity, Analytics & Profile Settings (Package 5) ---

export function listWorklistItems(params?: {
  search?: string;
  status?: string;
  sort_by?: "created_at" | "updated_at" | "patient_code" | "review_status";
  sort_dir?: "asc" | "desc";
  limit?: number;
  offset?: number;
}): Promise<WorklistListResponse> {
  const qs = new URLSearchParams();
  if (params?.search) qs.set("search", params.search);
  if (params?.status) qs.set("status", params.status);
  if (params?.sort_by) qs.set("sort_by", params.sort_by);
  if (params?.sort_dir) qs.set("sort_dir", params.sort_dir);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const query = qs.toString();
  return request<WorklistListResponse>(
    `/api/v1/worklists/current/items${query ? `?${query}` : ""}`
  );
}

export function addWorklistItem(payload: {
  patient_id: string;
  notes?: string | null;
}): Promise<WorklistItem> {
  return request<WorklistItem>("/api/v1/worklists/current/items", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateWorklistItem(
  itemId: string,
  payload: {
    review_status?: WorklistReviewStatus;
    notes?: string | null;
  }
): Promise<WorklistItem> {
  return request<WorklistItem>(
    `/api/v1/worklists/current/items/${encodeURIComponent(itemId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    }
  );
}

export function removeWorklistItem(itemId: string): Promise<void> {
  return request<void>(
    `/api/v1/worklists/current/items/${encodeURIComponent(itemId)}`,
    { method: "DELETE" }
  );
}

export function getWorklistCapacity(): Promise<WorklistCapacity> {
  return request<WorklistCapacity>("/api/v1/worklists/current/capacity");
}

export function updateWorklistCapacity(capacity: number): Promise<WorklistCapacity> {
  return request<WorklistCapacity>("/api/v1/worklists/current/capacity", {
    method: "PATCH",
    body: JSON.stringify({ capacity }),
  });
}

export function getWorklistSummary(): Promise<WorklistSummaryResponse> {
  return request<WorklistSummaryResponse>("/api/v1/worklists/current/summary");
}

export function getOperationalAnalytics(params?: {
  range?: "7d" | "30d" | "90d" | "all";
  date_from?: string;
  date_to?: string;
}): Promise<OperationalAnalyticsResponse> {
  const qs = new URLSearchParams();
  if (params?.range) qs.set("range", params.range);
  if (params?.date_from) qs.set("date_from", params.date_from);
  if (params?.date_to) qs.set("date_to", params.date_to);
  const query = qs.toString();
  return request<OperationalAnalyticsResponse>(
    `/api/v1/analytics/overview${query ? `?${query}` : ""}`
  );
}

export function updateMyProfile(payload: {
  display_name: string;
}): Promise<AuthUser> {
  return request<AuthUser>("/api/v1/users/me", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function getMySettings(): Promise<UserSettingsResponse> {
  return request<UserSettingsResponse>("/api/v1/users/me/settings");
}

export function updateMySettings(payload: {
  worklist_capacity?: number;
  default_page_size?: number;
  compact_density?: boolean;
}): Promise<UserSettingsResponse> {
  return request<UserSettingsResponse>("/api/v1/users/me/settings", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function getAssessmentResearchPrediction(
  assessmentId: string
): Promise<ResearchPredictionResultResponse | null> {
  return request<ResearchPredictionResultResponse | null>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/research-prediction`
  );
}
