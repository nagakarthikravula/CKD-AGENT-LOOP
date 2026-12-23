import type { AccountStatus, UserRole } from "./auth";

export interface AdminAuditItem {
  id: string;
  actor_user_id: string | null;
  event_type: string;
  entity_type: string;
  entity_id: string | null;
  outcome: "SUCCESS" | "FAILURE" | "DENIED";
  request_id: string | null;
  summary: string | null;
  occurred_at: string;
}

export interface AdminDashboardResponse {
  total_staff: number;
  pending_requests: number;
  approved_staff: number;
  rejected_or_disabled_staff: number;
  synthetic_patient_count: number;
  database_ready: boolean;
  approved_model_available: boolean;
  prediction_enabled: boolean;
  recent_activity: AdminAuditItem[];
}

export interface AdminStaffItem {
  id: string;
  email: string;
  display_name: string;
  role: UserRole;
  account_status: AccountStatus;
  approved_by_user_id: string | null;
  approved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AdminStaffListResponse {
  items: AdminStaffItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface StaffAccessRequestItem {
  id: string;
  requesting_user_id: string;
  email: string;
  display_name: string;
  role: UserRole;
  account_status: AccountStatus;
  request_status: "PENDING" | "APPROVED" | "REJECTED" | "CANCELLED";
  reviewer_user_id: string | null;
  rejection_reason: string | null;
  requested_at: string;
  reviewed_at: string | null;
}

export interface StaffAccessRequestListResponse {
  items: StaffAccessRequestItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface SystemSettingsResponse {
  patient_inactivity_review_days: number;
  updated_at: string;
}

export interface AdminAuditListResponse {
  items: AdminAuditItem[];
  total: number;
  limit: number;
  offset: number;
}
