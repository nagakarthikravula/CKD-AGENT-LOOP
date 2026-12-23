import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { AlertBanner, Button, StateNotice, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import { ApiClientError, getAssessments } from "../services/api";
import type { AssessmentRecord } from "../types/clinical";

const PAGE_SIZE = 10;

export function AssessmentHistoryPage() {
  const [statusFilter, setStatusFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [items, setItems] = useState<AssessmentRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    getAssessments({
      status: statusFilter || undefined,
      limit: PAGE_SIZE,
      offset,
    })
      .then((res) => {
        if (active) {
          setItems(res.items);
          setTotal(res.total);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to load assessments."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [statusFilter, offset]);

  return (
    <AppShellLayout title="Assessment History">
      <div className="card">
        <div className="toolbar" style={{ justifyContent: "space-between" }}>
          <div style={{ display: "flex", gap: "10px", alignItems: "center" }}>
            <label htmlFor="asm-status-filter" className="form-label" style={{ margin: 0 }}>
              Workflow Status:
            </label>
            <select
              id="asm-status-filter"
              className="form-select"
              style={{ width: "220px" }}
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setOffset(0);
              }}
            >
              <option value="">All Statuses</option>
              <option value="DRAFT">Draft</option>
              <option value="VALIDATED">Validated</option>
              <option value="SUBMITTED_AWAITING_MODEL">Submitted (Awaiting Model)</option>
              <option value="CANCELLED">Cancelled</option>
            </select>
          </div>
          <Link to="/staff/assessments/new" className="btn btn-primary btn-sm">
            New Assessment
          </Link>
        </div>

        {error && <AlertBanner tone="error">{error}</AlertBanner>}

        {loading ? (
          <StateNotice loading title="Loading assessments" message="Retrieving assessment records..." />
        ) : items.length === 0 ? (
          <StateNotice title="No assessments found" message="No assessment records match the selected filter." />
        ) : (
          <>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Assessment ID</th>
                    <th>Workflow Status</th>
                    <th>Prediction Status</th>
                    <th>Created</th>
                    <th>Submitted</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((a) => (
                    <tr key={a.id}>
                      <td><code>{a.id.slice(0, 8)}</code></td>
                      <td>
                        <StatusBadge
                          tone={
                            a.assessment_status === "SUBMITTED_AWAITING_MODEL"
                              ? "success"
                              : a.assessment_status === "CANCELLED"
                                ? "danger"
                                : "warning"
                          }
                        >
                          {a.assessment_status}
                        </StatusBadge>
                      </td>
                      <td>{a.prediction_status}</td>
                      <td>{new Date(a.created_at).toLocaleDateString()}</td>
                      <td>
                        {a.submitted_at
                          ? new Date(a.submitted_at).toLocaleDateString()
                          : "—"}
                      </td>
                      <td>
                        <div style={{ display: "flex", gap: "6px" }}>
                          <Link
                            to={`/staff/assessments/${a.id}`}
                            className="btn btn-secondary btn-sm"
                          >
                            View
                          </Link>
                          {(a.assessment_status === "DRAFT" ||
                            a.assessment_status === "VALIDATED") && (
                            <Link
                              to={`/staff/assessments/new?draftId=${a.id}`}
                              className="btn btn-primary btn-sm"
                            >
                              Resume
                            </Link>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="toolbar" style={{ marginTop: "14px", marginBottom: 0, justifyContent: "space-between" }}>
              <span style={{ fontSize: "0.86rem", color: "var(--color-text-muted)" }}>
                Showing {items.length} of {total} assessments
              </span>
              <div style={{ display: "flex", gap: "8px" }}>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                >
                  Previous
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={offset + PAGE_SIZE >= total}
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                >
                  Next
                </Button>
              </div>
            </div>
          </>
        )}
      </div>
    </AppShellLayout>
  );
}
