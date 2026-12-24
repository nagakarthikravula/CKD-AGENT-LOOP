import { Link, useLocation } from "react-router-dom";
import { Clock } from "lucide-react";

import { AlertBanner, StatusBadge } from "../components/ui/Primitives";
import { AuthLayout } from "../layouts/AuthLayout";

interface RegistrationLocationState {
  email?: string;
  displayName?: string;
  message?: string;
}

export function RegistrationStatusPage() {
  const location = useLocation();
  const state = (location.state ?? {}) as RegistrationLocationState;

  return (
    <AuthLayout subtitle="Access Request Status">
      <div style={{ textAlign: "center" }}>
        <div
          style={{
            width: "52px",
            height: "52px",
            borderRadius: "999px",
            background: "var(--color-warning-bg)",
            color: "var(--color-warning-text)",
            display: "inline-grid",
            placeItems: "center",
            marginBottom: "12px",
          }}
        >
          <Clock size={26} />
        </div>

        <h2 style={{ margin: "0 0 8px", color: "var(--color-primary)" }}>
          Access Request Submitted
        </h2>
        <div style={{ marginBottom: "14px" }}>
          <StatusBadge tone="warning">Pending Administrator Approval</StatusBadge>
        </div>
      </div>

      <AlertBanner tone="info">
        {state.message ??
          "Your clinical staff registration request has been recorded. An administrator must approve your account before you can sign in."}
      </AlertBanner>

      {state.email && (
        <div
          style={{
            padding: "12px",
            borderRadius: "var(--radius-sm)",
            background: "var(--color-bg)",
            border: "1px solid var(--color-border)",
            fontSize: "0.88rem",
            marginBottom: "16px",
          }}
        >
          <div>
            <strong>Applicant:</strong> {state.displayName}
          </div>
          <div>
            <strong>Email:</strong> {state.email}
          </div>
          <div>
            <strong>Assigned Role:</strong> Clinical Staff
          </div>
        </div>
      )}

      <Link to="/login" className="btn btn-primary" style={{ width: "100%" }}>
        Return to Sign In
      </Link>
    </AuthLayout>
  );
}
