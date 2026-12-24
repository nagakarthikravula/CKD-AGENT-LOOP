import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import {
  AlertBanner,
  Button,
  StatusBadge,
  TextField,
} from "../components/ui/Primitives";
import { useAuth } from "../context/AuthContext";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  ApiClientError,
  changePassword,
  getMySettings,
  updateMyProfile,
  updateMySettings,
} from "../services/api";

export function ProfileSettingsPage() {
  const { user, refreshUser } = useAuth();
  const navigate = useNavigate();

  const [displayName, setDisplayName] = useState(user?.display_name ?? "");
  const [profileSaving, setProfileSaving] = useState(false);
  const [profileMsg, setProfileMsg] = useState("");
  const [profileError, setProfileError] = useState("");

  const [capacity, setCapacity] = useState<number>(100);
  const [pageSize, setPageSize] = useState<number>(20);
  const [compactDensity, setCompactDensity] = useState<boolean>(false);
  const [settingsLoading, setSettingsLoading] = useState(true);
  const [settingsSaving, setSettingsSaving] = useState(false);
  const [settingsMsg, setSettingsMsg] = useState("");
  const [settingsError, setSettingsError] = useState("");

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPasswords, setShowPasswords] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  useEffect(() => {
    let active = true;
    getMySettings()
      .then((res) => {
        if (active) {
          setCapacity(res.worklist_capacity);
          setPageSize(res.default_page_size);
          setCompactDensity(res.compact_density);
        }
      })
      .catch((err) => {
        if (active) {
          setSettingsError(
            err instanceof ApiClientError ? err.message : "Failed to load preferences."
          );
        }
      })
      .finally(() => {
        if (active) setSettingsLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleSaveProfile(event: FormEvent) {
    event.preventDefault();
    setProfileMsg("");
    setProfileError("");
    if (displayName.trim().length < 2) {
      setProfileError("Display name must be at least 2 characters.");
      return;
    }
    setProfileSaving(true);
    try {
      await updateMyProfile({ display_name: displayName.trim() });
      await refreshUser();
      setProfileMsg("Profile display name updated.");
    } catch (err) {
      setProfileError(
        err instanceof ApiClientError ? err.message : "Failed to update profile."
      );
    } finally {
      setProfileSaving(false);
    }
  }

  async function handleSaveSettings(event: FormEvent) {
    event.preventDefault();
    setSettingsMsg("");
    setSettingsError("");
    setSettingsSaving(true);
    try {
      const payload: {
        worklist_capacity?: number;
        default_page_size: number;
        compact_density: boolean;
      } = {
        default_page_size: pageSize,
        compact_density: compactDensity,
      };
      if (user?.role === "CLINICAL_STAFF") {
        payload.worklist_capacity = capacity;
      }
      const updated = await updateMySettings(payload);
      setCapacity(updated.worklist_capacity);
      setPageSize(updated.default_page_size);
      setCompactDensity(updated.compact_density);
      setSettingsMsg("Preferences saved to your account.");
    } catch (err) {
      setSettingsError(
        err instanceof ApiClientError ? err.message : "Failed to save preferences."
      );
    } finally {
      setSettingsSaving(false);
    }
  }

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
      await refreshUser();
      navigate("/login", { replace: true });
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
      <div className="grid-two-col" style={{ alignItems: "stretch" }}>
        <section
          className="card"
          style={{ display: "flex", flexDirection: "column", height: "100%" }}
        >
          <div className="card-header">
            <h3 className="card-title">Account Information</h3>
            <StatusBadge tone="success">{user?.account_status ?? "APPROVED"}</StatusBadge>
          </div>
          {profileError && <AlertBanner tone="error">{profileError}</AlertBanner>}
          {profileMsg && <AlertBanner tone="success">{profileMsg}</AlertBanner>}

          <form
            onSubmit={(e) => void handleSaveProfile(e)}
            noValidate
            style={{
              display: "flex",
              flexDirection: "column",
              justifyContent: "space-between",
              flex: 1,
              gap: "12px",
            }}
          >
            <div>
              <TextField
                id="profile-display-name"
                label="Display Name"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                required
              />
              <div style={{ display: "grid", gap: "8px", fontSize: "0.92rem", marginBottom: "8px" }}>
                <div>
                  <strong>Email (Read-Only):</strong> {user?.email}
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
            </div>
            <div style={{ display: "flex", justifyContent: "flex-start" }}>
              <Button type="submit" disabled={profileSaving}>
                {profileSaving ? "Saving..." : "Save Profile"}
              </Button>
            </div>
          </form>
        </section>

        <section
          className="card"
          style={{ display: "flex", flexDirection: "column", height: "100%" }}
        >
          <div className="card-header">
            <h3 className="card-title">Operational Preferences</h3>
          </div>
          {settingsError && <AlertBanner tone="error">{settingsError}</AlertBanner>}
          {settingsMsg && <AlertBanner tone="success">{settingsMsg}</AlertBanner>}
          {settingsLoading ? (
            <p className="muted-text">Loading preferences...</p>
          ) : (
            <form
              onSubmit={(e) => void handleSaveSettings(e)}
              noValidate
              style={{
                display: "flex",
                flexDirection: "column",
                justifyContent: "space-between",
                flex: 1,
                gap: "12px",
              }}
            >
              <div>
                {user?.role === "CLINICAL_STAFF" && (
                  <div className="form-field">
                    <label htmlFor="pref-worklist-capacity">Preferred Worklist Capacity</label>
                    <select
                      id="pref-worklist-capacity"
                      className="form-select"
                      value={capacity}
                      onChange={(e) => setCapacity(Number(e.target.value))}
                    >
                      <option value={100}>100 active patients</option>
                      <option value={200}>200 active patients</option>
                      <option value={300}>300 active patients</option>
                    </select>
                  </div>
                )}

                <div className="form-field">
                  <label htmlFor="pref-page-size">Default List Page Size</label>
                  <select
                    id="pref-page-size"
                    className="form-select"
                    value={pageSize}
                    onChange={(e) => setPageSize(Number(e.target.value))}
                  >
                    <option value={10}>10 rows per page</option>
                    <option value={20}>20 rows per page</option>
                    <option value={50}>50 rows per page</option>
                  </select>
                </div>

                <div
                  className="form-field"
                  style={{ display: "flex", alignItems: "center", gap: "10px", marginBottom: 0 }}
                >
                  <input
                    id="pref-compact-density"
                    type="checkbox"
                    style={{ width: "auto", margin: 0 }}
                    checked={compactDensity}
                    onChange={(e) => setCompactDensity(e.target.checked)}
                  />
                  <label htmlFor="pref-compact-density" style={{ marginBottom: 0, cursor: "pointer" }}>
                    Compact table density
                  </label>
                </div>
              </div>

              <div style={{ display: "flex", justifyContent: "flex-start" }}>
                <Button type="submit" disabled={settingsSaving}>
                  {settingsSaving ? "Saving..." : "Save Preferences"}
                </Button>
              </div>
            </form>
          )}
        </section>
      </div>

      <section className="card" style={{ marginTop: "20px" }}>
        <div className="card-header">
          <h3 className="card-title">Change Password</h3>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setShowPasswords((v) => !v)}
          >
            {showPasswords ? "Hide Passwords" : "Show Passwords"}
          </button>
        </div>
        <p className="muted-text" style={{ marginTop: 0 }}>
          Changing your password revokes all existing sessions and requires signing back in.
        </p>

        {error && <AlertBanner tone="error">{error}</AlertBanner>}
        {success && <AlertBanner tone="success">{success}</AlertBanner>}

        <form onSubmit={(e) => void handleChangePassword(e)} noValidate>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              gap: "14px",
              marginBottom: "14px",
            }}
          >
            <TextField
              id="current-password"
              label="Current Password"
              type={showPasswords ? "text" : "password"}
              autoComplete="current-password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              required
            />
            <TextField
              id="new-password"
              label="New Password"
              type={showPasswords ? "text" : "password"}
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              required
            />
            <TextField
              id="confirm-new-password"
              label="Confirm New Password"
              type={showPasswords ? "text" : "password"}
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              required
            />
          </div>
          <Button type="submit" disabled={submitting}>
            {submitting ? "Updating..." : "Update Password"}
          </Button>
        </form>
      </section>
    </AppShellLayout>
  );
}
