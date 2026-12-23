import { useState, type FormEvent } from "react";

import {
  AlertBanner,
  Button,
  StatusBadge,
  TextField,
} from "../components/ui/Primitives";
import { useAuth } from "../context/AuthContext";
import { AppShellLayout } from "../layouts/AppShellLayout";
import { ApiClientError, changePassword } from "../services/api";

export function ProfileSettingsPage() {
  const { user } = useAuth();

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function handleChangePassword(event: FormEvent) {
    event.preventDefault();
    setError("");
    setSuccess("");

    if (!currentPassword) {
      setError("Enter your current password.");
      return;
    }
    if (newPassword.length < 8 || newPassword.length > 128) {
      setError("New password must be between 8 and 128 characters.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("New passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      const res = await changePassword({
        current_password: currentPassword,
        new_password: newPassword,
        confirm_password: confirmPassword,
      });
      setSuccess(res.message);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : "Failed to update password."
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AppShellLayout title="Profile & Settings">
      <div className="grid-two-col">
        <section className="card">
          <div className="card-header">
            <h3 className="card-title">Account Information</h3>
            <StatusBadge tone="success">{user?.account_status ?? "APPROVED"}</StatusBadge>
          </div>
          <div style={{ display: "grid", gap: "10px", fontSize: "0.94rem" }}>
            <div>
              <strong>Display Name:</strong> {user?.display_name}
            </div>
            <div>
              <strong>Email:</strong> {user?.email}
            </div>
            <div>
              <strong>Authorized Role:</strong>{" "}
              {user?.role === "ADMIN" ? "Administrator" : "Clinical Staff"}
            </div>
            <div>
              <strong>Member Since:</strong>{" "}
              {user?.created_at ? new Date(user.created_at).toLocaleDateString() : "—"}
            </div>
          </div>
        </section>

        <section className="card">
          <div className="card-header">
            <h3 className="card-title">Change Password</h3>
          </div>

          {error && <AlertBanner tone="error">{error}</AlertBanner>}
          {success && <AlertBanner tone="success">{success}</AlertBanner>}

          <form onSubmit={(e) => void handleChangePassword(e)} noValidate>
            <TextField
              id="current-password"
              label="Current Password"
              type="password"
              autoComplete="current-password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              disabled={submitting}
            />
            <TextField
              id="new-password"
              label="New Password"
              type="password"
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              disabled={submitting}
            />
            <TextField
              id="confirm-new-password"
              label="Confirm New Password"
              type="password"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              disabled={submitting}
            />
            <Button type="submit" disabled={submitting}>
              {submitting ? "Updating..." : "Update Password"}
            </Button>
          </form>
        </section>
      </div>
    </AppShellLayout>
  );
}
