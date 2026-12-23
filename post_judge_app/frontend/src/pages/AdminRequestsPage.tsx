import { useCallback, useEffect, useState } from "react";
import { Check, X } from "lucide-react";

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
  getAdminStaffRequests,
  rejectStaffRequest,
} from "../services/api";
import type { StaffAccessRequestItem } from "../types/admin";

export function AdminRequestsPage() {
  const [statusFilter, setStatusFilter] = useState("PENDING");
  const [items, setItems] = useState<StaffAccessRequestItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const [approveTarget, setApproveTarget] = useState<StaffAccessRequestItem | null>(null);
  const [rejectTarget, setRejectTarget] = useState<StaffAccessRequestItem | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [busy, setBusy] = useState(false);

  const loadRequests = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await getAdminStaffRequests(statusFilter || undefined);
      setItems(res.items);
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : "Failed to load staff requests."
      );
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    let active = true;
    getAdminStaffRequests(statusFilter || undefined)
      .then((res) => {
        if (active) {
          setItems(res.items);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to load staff requests."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [statusFilter]);

  async function handleApprove() {
    if (!approveTarget) return;
    setBusy(true);
    setMessage("");
    setError("");
    try {
      await approveStaffRequest(approveTarget.id);
      setMessage(`Approved ${approveTarget.display_name}.`);
      setApproveTarget(null);
      await loadRequests();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Approval failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleReject() {
    if (!rejectTarget) return;
    setBusy(true);
    setMessage("");
    setError("");
    try {
      await rejectStaffRequest(rejectTarget.id, rejectReason.trim() || undefined);
      setMessage(`Rejected ${rejectTarget.display_name}.`);
      setRejectTarget(null);
      setRejectReason("");
      await loadRequests();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Rejection failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShellLayout title="Staff Access Requests">
      <div className="card">
        <div className="toolbar">
          <label htmlFor="req-status-filter" className="form-label" style={{ margin: 0 }}>
            Filter Status:
          </label>
          <select
            id="req-status-filter"
            className="form-select"
            style={{ width: "200px" }}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="PENDING">Pending</option>
            <option value="APPROVED">Approved</option>
            <option value="REJECTED">Rejected</option>
            <option value="">All Requests</option>
          </select>
        </div>

        {error && <AlertBanner tone="error">{error}</AlertBanner>}
        {message && <AlertBanner tone="success">{message}</AlertBanner>}

        {loading ? (
          <StateNotice loading title="Loading requests" message="Retrieving staff access requests..." />
        ) : items.length === 0 ? (
          <StateNotice
            title="No requests found"
            message="There are no staff access requests matching the selected filter."
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Request Status</th>
                  <th>Requested At</th>
                  <th>Reason</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.id}>
                    <td>{item.display_name}</td>
                    <td>{item.email}</td>
                    <td>
                      <StatusBadge
                        tone={
                          item.request_status === "APPROVED"
                            ? "success"
                            : item.request_status === "PENDING"
                              ? "warning"
                              : "danger"
                        }
                      >
                        {item.request_status}
                      </StatusBadge>
                    </td>
                    <td>{new Date(item.requested_at).toLocaleString()}</td>
                    <td>{item.rejection_reason ?? "—"}</td>
                    <td>
                      {item.request_status === "PENDING" ? (
                        <div style={{ display: "flex", gap: "6px" }}>
                          <Button size="sm" onClick={() => setApproveTarget(item)}>
                            <Check size={14} /> Approve
                          </Button>
                          <Button
                            size="sm"
                            variant="danger"
                            onClick={() => setRejectTarget(item)}
                          >
                            <X size={14} /> Reject
                          </Button>
                        </div>
                      ) : (
                        <span style={{ color: "var(--color-text-muted)", fontSize: "0.82rem" }}>
                          Reviewed
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <ModalDialog
        open={Boolean(approveTarget)}
        title="Approve Staff Access"
        onClose={() => setApproveTarget(null)}
      >
        <p style={{ marginTop: 0 }}>
          Grant Clinical Staff access to <strong>{approveTarget?.display_name}</strong> ({approveTarget?.email})?
        </p>
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setApproveTarget(null)}>
            Cancel
          </Button>
          <Button onClick={() => void handleApprove()} disabled={busy}>
            Approve
          </Button>
        </div>
      </ModalDialog>

      <ModalDialog
        open={Boolean(rejectTarget)}
        title="Reject Staff Access"
        onClose={() => {
          setRejectTarget(null);
          setRejectReason("");
        }}
      >
        <p style={{ marginTop: 0 }}>
          Reject access request for <strong>{rejectTarget?.display_name}</strong> ({rejectTarget?.email})?
        </p>
        <div className="form-field">
          <label className="form-label" htmlFor="req-reject-reason">
            Rejection Reason (optional)
          </label>
          <textarea
            id="req-reject-reason"
            className="form-textarea"
            rows={3}
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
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
          <Button variant="danger" onClick={() => void handleReject()} disabled={busy}>
            Reject
          </Button>
        </div>
      </ModalDialog>
    </AppShellLayout>
  );
}
