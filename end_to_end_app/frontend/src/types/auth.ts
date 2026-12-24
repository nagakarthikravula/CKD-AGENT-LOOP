export type UserRole = "ADMIN" | "CLINICAL_STAFF";
export type AccountStatus = "PENDING" | "APPROVED" | "REJECTED" | "DISABLED" | "ARCHIVED";

export interface AuthUser {
  id: string;
  email: string;
  display_name: string;
  role: UserRole;
  account_status: AccountStatus;
  approved_at: string | null;
  created_at: string;
}

export interface RegisterRequestPayload {
  full_name: string;
  email: string;
  password: string;
  confirm_password: string;
}

export interface RegisterResponse {
  id: string;
  email: string;
  display_name: string;
  role: "CLINICAL_STAFF";
  account_status: "PENDING";
  message: string;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface ChangePasswordPayload {
  current_password: string;
  new_password: string;
  confirm_password: string;
}
