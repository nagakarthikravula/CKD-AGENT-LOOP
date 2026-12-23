import type { ReactNode } from "react";
import { Navigate } from "react-router-dom";

import { StateNotice } from "./ui/Primitives";
import { useAuth } from "../context/AuthContext";
import type { UserRole } from "../types/auth";

export function ProtectedRoute({
  allowedRole,
  children,
}: {
  allowedRole: UserRole;
  children: ReactNode;
}) {
  const { user, loading, backendUnavailable, refreshUser } = useAuth();

  if (loading) {
    return (
      <div className="auth-page">
        <StateNotice
          loading
          title="Verifying session"
          message="Checking your authenticated session with the Jatayuu – CKD backend..."
        />
      </div>
    );
  }

  if (backendUnavailable) {
    return (
      <div className="auth-page">
        <StateNotice
          title="Backend service unavailable"
          message="Unable to verify your session because the FastAPI backend is unreachable."
          action={
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void refreshUser()}
            >
              Retry Connection
            </button>
          }
        />
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  if (user.role !== allowedRole) {
    const home = user.role === "ADMIN" ? "/admin/dashboard" : "/staff/dashboard";
    return <Navigate to={home} replace />;
  }

  return <>{children}</>;
}

export function HomeRedirect() {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="auth-page">
        <StateNotice
          loading
          title="Loading Jatayuu – CKD"
          message="Checking authentication status..."
        />
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  return (
    <Navigate
      to={user.role === "ADMIN" ? "/admin/dashboard" : "/staff/dashboard"}
      replace
    />
  );
}
