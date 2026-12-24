import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Check,
  Database,
  ShieldAlert,
  UserCheck,
  UserPlus,
  Users,
  X,
} from "lucide-react";

import {
  AlertBanner,
  Button,
  ModalDialog,
  StateNotice,
  StatusBadge,
} from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  ApiClientError,
  approveStaffRequest,
  getAdminDashboard,
  getAdminStaffRequests,
  getResearchModelStatus,
  rejectStaffRequest,
} from "../services/api";
import type { AdminDashboardResponse, StaffAccessRequestItem } from "../types/admin";
import type { ResearchModelStatusResponse } from "../types/clinical";

export function AdminDashboardPage() {
  const [dashboard, setDashboard] = useState<AdminDashboardResponse | null>(null);
  const [researchModel, setResearchModel] = useState<ResearchModelStatusResponse | null>(null);
  const [pendingList, setPendingList] = useState<StaffAccessRequestItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [actionMsg, setActionMsg] = useState("");

  const [approveTarget, setApproveTarget] = useState<StaffAccessRequestItem | null>(null);
  const [rejectTarget, setRejectTarget] = useState<StaffAccessRequestItem | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setError("");
    try {
      const [dash, reqs, resModel] = await Promise.all([
        getAdminDashboard(),
        getAdminStaffRequests("PENDING"),
        getResearchModelStatus().catch(() => null),
      ]);
      setDashboard(dash);
      setPendingList(reqs.items);
      setResearchModel(resModel);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Failed to load administrator dashboard."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([
      getAdminDashboard(),
      getAdminStaffRequests("PENDING"),
      getResearchModelStatus().catch(() => null),
    ])
      .then(([dash, reqs, resModel]) => {
        if (active) {
          setDashboard(dash);
          setPendingList(reqs.items);
          setResearchModel(resModel);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError
              ? err.message
              : "Failed to load administrator dashboard."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleApprove() {
    if (!approveTarget) return;
    setBusyId(approveTarget.id);
    setActionMsg("");
    try {
      await approveStaffRequest(approveTarget.id);
      setActionMsg(`Approved access for ${approveTarget.display_name}.`);
      setApproveTarget(null);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Approval failed.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleReject() {
    if (!rejectTarget) return;
    setBusyId(rejectTarget.id);
    setActionMsg("");
    try {
      await rejectStaffRequest(rejectTarget.id, rejectReason.trim() || undefined);
      setActionMsg(`Rejected access request for ${rejectTarget.display_name}.`);
      setRejectTarget(null);
      setRejectReason("");
      await loadData();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Rejection failed.");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <AppShellLayout title="Administrator Dashboard">
      {loading && (
        <StateNotice
          loading
          title="Loading dashboard"
          message="Fetching live database statistics and pending access requests..."
        />
      )}

      {!loading && error && <AlertBanner tone="error">{error}</AlertBanner>}
      {actionMsg && <AlertBanner tone="success">{actionMsg}</AlertBanner>}

      {!loading && dashboard && (
        <>
          <div className="welcome-banner">
            <div>
              <h2>System & Staff Governance</h2>
              <p>Manage clinical staff access requests, monitor audit activity, and verify system readiness.</p>
            </div>
            <StatusBadge tone={researchModel?.available ? "info" : "warning"}>
              {researchModel?.available
                ? "Published Research Model — Available (Research Only) · Approved Clinical Model — Unavailable"
                : "Published Research Model — Unavailable · Approved Clinical Model — Unavailable"}
            </StatusBadge>
          </div>

          <div className="stats-grid">
            <div className="card stat-card">
              <div className="stat-icon">
                <Users size={22} />
              </div>
              <div>
                <div className="stat-label">Total Staff</div>
                <div className="stat-value">{dashboard.total_staff}</div>
              </div>
            </div>

            <div className="card stat-card">
              <div className="stat-icon">
                <UserPlus size={22} />
              </div>
              <div>
                <div className="stat-label">Pending Requests</div>
                <div className="stat-value">{dashboard.pending_requests}</div>
              </div>
            </div>

            <div className="card stat-card">
              <div className="stat-icon">
                <UserCheck size={22} />
              </div>
              <div>
                <div className="stat-label">Approved Staff</div>
                <div className="stat-value">{dashboard.approved_staff}</div>
              </div>
            </div>

            <div className="card stat-card">
              <div className="stat-icon">
                <Database size={22} />
              </div>
              <div>
                <div className="stat-label">Synthetic Patients</div>
                <div className="stat-value">{dashboard.synthetic_patient_count}</div>
              </div>
            </div>
          </div>

          <div className="grid-two-col">
            <section className="card">
              <div className="card-header">
                <h3 className="card-title">
                  Pending Staff Requests ({pendingList.length})
                </h3>
                <Link to="/admin/staff/requests" className="btn btn-secondary btn-sm">
                  View All
                </Link>
              </div>

              {pendingList.length === 0 ? (
                <p style={{ color: "var(--color-text-muted)", margin: 0 }}>
                  No pending staff access requests at this time.
                </p>
              ) : (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Name</th>
                        <th>Email</th>
                        <th>Status</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {pendingList.slice(0, 5).map((item) => (
                        <tr key={item.id}>
                          <td>{item.display_name}</td>
                          <td>{item.email}</td>
                          <td>
                            <StatusBadge tone="warning">Pending</StatusBadge>
                          </td>
                          <td>
                            <div style={{ display: "flex", gap: "6px" }}>
                              <Button
                                size="sm"
                                onClick={() => setApproveTarget(item)}
                                disabled={busyId === item.id}
                              >
                                <Check size={14} /> Approve
                              </Button>
                              <Button
                                size="sm"
                                variant="danger"
                                onClick={() => setRejectTarget(item)}
                                disabled={busyId === item.id}
                              >
                                <X size={14} /> Reject
                              </Button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="card">
              <div className="card-header">
                <h3 className="card-title">System Summary</h3>
                <Link to="/admin/system-status" className="btn btn-secondary btn-sm">
                  Details
                </Link>
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: "12px", fontSize: "0.9rem" }}>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Database Readiness</span>
                  <StatusBadge tone={dashboard.database_ready ? "success" : "danger"}>
                    {dashboard.database_ready ? "Ready" : "Unavailable"}
                  </StatusBadge>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Approved Clinical Model</span>
                  <StatusBadge tone="warning">Unavailable</StatusBadge>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Approved Clinical Prediction</span>
                  <StatusBadge tone="danger">Disabled</StatusBadge>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Published Research Model</span>
                  <StatusBadge tone={researchModel?.available ? "success" : "warning"}>
                    {researchModel?.available ? "Available (Research Only)" : "Unavailable"}
                  </StatusBadge>
                </div>
                {researchModel && (
                  <div style={{ fontSize: "0.8rem", color: "var(--color-text-muted)", borderTop: "1px solid var(--color-border)", paddingTop: "8px" }}>
                    <div><strong>Model Family:</strong> {researchModel.model_family}</div>
                    <div><strong>Target:</strong> <code>{researchModel.target}</code> ({researchModel.feature_count} features)</div>
                    <div><strong>Connectivity:</strong> {researchModel.connectivity} · <strong>Classification:</strong> {researchModel.classification}</div>
                    <div><strong>Last Verified:</strong> {new Date(researchModel.last_verified_at_utc).toLocaleString()}</div>
                  </div>
                )}
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Rejected / Disabled Staff</span>
                  <strong>{dashboard.rejected_or_disabled_staff}</strong>
                </div>
              </div>
            </section>
          </div>

          <section className="card" style={{ marginTop: "20px" }}>
            <div className="card-header">
              <h3 className="card-title">Recent Administrative Activity</h3>
              <Link to="/admin/audit" className="btn btn-secondary btn-sm">
                <ShieldAlert size={14} /> Full Audit Log
              </Link>
            </div>

            {dashboard.recent_activity.length === 0 ? (
              <p style={{ color: "var(--color-text-muted)", margin: 0 }}>
                No audit events recorded yet.
              </p>
            ) : (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Event</th>
                      <th>Outcome</th>
                      <th>Summary</th>
                      <th>Timestamp (UTC)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {dashboard.recent_activity.map((ev) => (
                      <tr key={ev.id}>
                        <td><code>{ev.event_type}</code></td>
                        <td>
                          <StatusBadge
                            tone={
                              ev.outcome === "SUCCESS"
                                ? "success"
                                : ev.outcome === "DENIED"
                                  ? "warning"
                                  : "danger"
                            }
                          >
                            {ev.outcome}
                          </StatusBadge>
                        </td>
                        <td>{ev.summary ?? "—"}</td>
                        <td>{new Date(ev.occurred_at).toLocaleString()}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}

      <ModalDialog
        open={Boolean(approveTarget)}
        title="Confirm Staff Approval"
        onClose={() => setApproveTarget(null)}
      >
        <p style={{ marginTop: 0 }}>
          Approve clinical staff access for <strong>{approveTarget?.display_name}</strong> ({approveTarget?.email})?
        </p>
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setApproveTarget(null)}>
            Cancel
          </Button>
          <Button onClick={() => void handleApprove()} disabled={Boolean(busyId)}>
            Confirm Approval
          </Button>
        </div>
      </ModalDialog>

      <ModalDialog
        open={Boolean(rejectTarget)}
        title="Confirm Staff Rejection"
        onClose={() => {
          setRejectTarget(null);
          setRejectReason("");
        }}
      >
        <p style={{ marginTop: 0 }}>
          Reject access request for <strong>{rejectTarget?.display_name}</strong> ({rejectTarget?.email})?
        </p>
        <div className="form-field">
          <label className="form-label" htmlFor="reject-reason">
            Rejection Reason (optional)
          </label>
          <textarea
            id="reject-reason"
            className="form-textarea"
            rows={3}
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            placeholder="Enter reason for audit record..."
          />
        </div>
        <div className="modal-actions">
          <Button
            variant="secondary"
            onClick={() => {
              setRejectTarget(null);
              setRejectReason("");
            }}
          >
            Cancel
          </Button>
          <Button variant="danger" onClick={() => void handleReject()} disabled={Boolean(busyId)}>
            Confirm Rejection
          </Button>
        </div>
      </ModalDialog>
    </AppShellLayout>
  );
}
