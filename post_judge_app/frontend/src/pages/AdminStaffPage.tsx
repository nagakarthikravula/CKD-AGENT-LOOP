import { useCallback, useEffect, useState } from "react";

import {
  AlertBanner,
  Button,
  ModalDialog,
  StateNotice,
  StatusBadge,
} from "../components/ui/Primitives";
import { useAuth } from "../context/AuthContext";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  ApiClientError,
  disableStaffUser,
  enableStaffUser,
  getAdminStaff,
} from "../services/api";
import type { AdminStaffItem } from "../types/admin";

export function AdminStaffPage() {
  const { user: currentUser } = useAuth();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [items, setItems] = useState<AdminStaffItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [target, setTarget] = useState<{
    item: AdminStaffItem;
    action: "disable" | "enable";
  } | null>(null);
  const [busy, setBusy] = useState(false);

  const loadStaff = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await getAdminStaff({
        search: search.trim() || undefined,
        status: statusFilter || undefined,
      });
      setItems(res.items);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to load staff.");
    } finally {
      setLoading(false);
    }
  }, [search, statusFilter]);

  useEffect(() => {
    let active = true;
    getAdminStaff({
      search: search.trim() || undefined,
      status: statusFilter || undefined,
    })
      .then((res) => {
        if (active) {
          setItems(res.items);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof ApiClientError ? err.message : "Failed to load staff.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [search, statusFilter]);

  async function handleConfirm() {
    if (!target) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      if (target.action === "disable") {
        await disableStaffUser(target.item.id);
        setMessage(`Disabled account ${target.item.email}.`);
      } else {
        await enableStaffUser(target.item.id);
        setMessage(`Re-enabled account ${target.item.email}.`);
      }
      setTarget(null);
      await loadStaff();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Operation failed.");
      setTarget(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShellLayout title="Staff Management">
      <div className="card">
        <div className="toolbar">
          <input
            type="search"
            className="form-input"
            style={{ maxWidth: "280px" }}
            placeholder="Search by name or email..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-label="Search staff"
          />
          <select
            className="form-select"
            style={{ width: "180px" }}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter by account status"
          >
            <option value="">All Statuses</option>
            <option value="APPROVED">Approved</option>
            <option value="PENDING">Pending</option>
            <option value="REJECTED">Rejected</option>
            <option value="DISABLED">Disabled</option>
          </select>
        </div>

        {error && <AlertBanner tone="error">{error}</AlertBanner>}
        {message && <AlertBanner tone="success">{message}</AlertBanner>}

        {loading ? (
          <StateNotice loading title="Loading staff directory" message="Fetching user accounts..." />
        ) : items.length === 0 ? (
          <StateNotice title="No users found" message="No accounts match the current search or filter." />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.id}>
                    <td>{item.display_name}</td>
                    <td>{item.email}</td>
                    <td>
                      <StatusBadge tone={item.role === "ADMIN" ? "info" : "success"}>
                        {item.role}
                      </StatusBadge>
                    </td>
                    <td>
                      <StatusBadge
                        tone={
                          item.account_status === "APPROVED"
                            ? "success"
                            : item.account_status === "PENDING"
                              ? "warning"
                              : "danger"
                        }
                      >
                        {item.account_status}
                      </StatusBadge>
                    </td>
                    <td>
                      {item.id === currentUser?.id ? (
                        <span style={{ color: "var(--color-text-muted)", fontSize: "0.82rem" }}>
                          Current session
                        </span>
                      ) : item.account_status === "APPROVED" ? (
                        <Button
                          size="sm"
                          variant="danger"
                          onClick={() => setTarget({ item, action: "disable" })}
                        >
                          Disable
                        </Button>
                      ) : item.account_status === "DISABLED" ? (
                        <Button
                          size="sm"
                          onClick={() => setTarget({ item, action: "enable" })}
                        >
                          Re-enable
                        </Button>
                      ) : (
                        <span style={{ color: "var(--color-text-muted)", fontSize: "0.82rem" }}>
                          —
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
        open={Boolean(target)}
        title={target?.action === "disable" ? "Disable Account" : "Re-enable Account"}
        onClose={() => setTarget(null)}
      >
        <p style={{ marginTop: 0 }}>
          {target?.action === "disable"
            ? `Disable access for ${target?.item.display_name} (${target?.item.email})? They will immediately lose access to protected endpoints.`
            : `Re-enable access for ${target?.item.display_name} (${target?.item.email})?`}
        </p>
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setTarget(null)}>
            Cancel
          </Button>
          <Button
            variant={target?.action === "disable" ? "danger" : "primary"}
            onClick={() => void handleConfirm()}
            disabled={busy}
          >
            Confirm
          </Button>
        </div>
      </ModalDialog>
    </AppShellLayout>
  );
}
