import type {
  AdminAuditListResponse,
  AdminDashboardResponse,
  AdminStaffItem,
  AdminStaffListResponse,
  StaffAccessRequestItem,
  StaffAccessRequestListResponse,
} from "../types/admin";
import type {
  AuthUser,
  ChangePasswordPayload,
  LoginPayload,
  RegisterRequestPayload,
  RegisterResponse,
} from "../types/auth";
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
