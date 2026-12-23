import { useEffect, useState } from "react";

import { AlertBanner, StateNotice, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import { ApiClientError, getAdminAudit } from "../services/api";
import type { AdminAuditItem } from "../types/admin";

export function AdminAuditPage() {
  const [outcome, setOutcome] = useState("");
  const [items, setItems] = useState<AdminAuditItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    getAdminAudit({ outcome: outcome || undefined })
      .then((res) => {
        if (active) {
          setItems(res.items);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to load audit events."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [outcome]);

  return (
    <AppShellLayout title="Audit Activity">
      <div className="card">
        <div className="toolbar">
          <label htmlFor="audit-outcome-filter" className="form-label" style={{ margin: 0 }}>
            Outcome:
          </label>
          <select
            id="audit-outcome-filter"
            className="form-select"
            style={{ width: "180px" }}
            value={outcome}
            onChange={(e) => setOutcome(e.target.value)}
          >
            <option value="">All Outcomes</option>
            <option value="SUCCESS">Success</option>
            <option value="FAILURE">Failure</option>
            <option value="DENIED">Denied</option>
          </select>
        </div>

        {error && <AlertBanner tone="error">{error}</AlertBanner>}

        {loading ? (
          <StateNotice loading title="Loading audit log" message="Retrieving security and administrative events..." />
        ) : items.length === 0 ? (
          <StateNotice title="No audit events" message="No audit records match the selected filter." />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Event Type</th>
                  <th>Entity</th>
                  <th>Outcome</th>
                  <th>Summary</th>
                  <th>Occurred At</th>
                </tr>
              </thead>
              <tbody>
                {items.map((ev) => (
                  <tr key={ev.id}>
                    <td><code>{ev.event_type}</code></td>
                    <td>{ev.entity_type}</td>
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
      </div>
    </AppShellLayout>
  );
}
