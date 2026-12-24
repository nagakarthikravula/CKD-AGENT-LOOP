import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { AlertBanner, Button, StateNotice, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  ApiClientError,
  archiveAssessment,
  getAssessments,
  restoreAssessment,
} from "../services/api";
import type { AssessmentRecord } from "../types/clinical";
import { formatAssessmentStatusLabel, formatPredictionStatusLabel } from "../utils/clinicalText";
import { formatISTDateTime } from "../utils/datetime";

const PAGE_SIZE = 10;

export function AssessmentHistoryPage() {
  const [statusFilter, setStatusFilter] = useState("");
  const [archivedFilter, setArchivedFilter] = useState<"exclude" | "only" | "all">("exclude");
  const [offset, setOffset] = useState(0);
  const [items, setItems] = useState<AssessmentRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  function reloadList() {
    getAssessments({
      status: statusFilter || undefined,
      archived: archivedFilter,
      limit: PAGE_SIZE,
      offset,
    })
      .then((res) => {
        setItems(res.items);
        setTotal(res.total);
        setError("");
      })
      .catch((err) => {
        setError(err instanceof ApiClientError ? err.message : "Unable to load assessments.");
      });
  }

  useEffect(() => {
    let active = true;
    getAssessments({
      status: statusFilter || undefined,
      archived: archivedFilter,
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
  }, [statusFilter, archivedFilter, offset]);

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
              <option value="VALIDATED">Ready to Submit</option>
              <option value="SUBMITTED_AWAITING_MODEL">Awaiting results</option>
              <option value="CANCELLED">Cancelled</option>
            </select>
            <select
              id="asm-archived-filter"
              className="form-select"
              style={{ width: "170px" }}
              aria-label="Archived assessments filter"
              value={archivedFilter}
              onChange={(e) => {
                setArchivedFilter(e.target.value as "exclude" | "only" | "all");
                setOffset(0);
              }}
            >
              <option value="exclude">Active History</option>
              <option value="only">Archived Only</option>
              <option value="all">All (Including Archived)</option>
            </select>
          </div>
          <Link to="/staff/assessments/new" className="btn btn-primary btn-sm">
            New Assessment
          </Link>
        </div>

        {error && <AlertBanner tone="error">{error}</AlertBanner>}
        {notice && <AlertBanner tone="success">{notice}</AlertBanner>}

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
                    <th>Patient</th>
                    <th>Assessment Date</th>
                    <th>Completion Status</th>
                    <th>Result Summary</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((a) => (
                    <tr key={a.id}>
                      <td>
                        <strong>{a.patient_name ?? "Synthetic Patient"}</strong>
                        <div className="muted-text" style={{ fontSize: "0.8rem" }}>
                          {a.patient_code ?? a.id.slice(0, 8)}
                        </div>
                      </td>
                      <td>{formatISTDateTime(a.assessment_cutoff_at)}</td>
                      <td>
                        {a.has_research_prediction ? (
                          <StatusBadge tone="success">Completed</StatusBadge>
                        ) : a.assessment_status === "SUBMITTED_AWAITING_MODEL" ? (
                          <StatusBadge tone="warning">
                            Saved — Additional Information Required
                          </StatusBadge>
                        ) : (
                          <StatusBadge
                            tone={a.assessment_status === "CANCELLED" ? "danger" : "warning"}
                          >
                            {formatAssessmentStatusLabel(a.assessment_status)}
                          </StatusBadge>
                        )}
                      </td>
                      <td>
                        {a.has_research_prediction &&
                        a.research_gradient_boosting_probability != null &&
                        a.research_logistic_regression_probability != null
                          ? `GBDT ${(a.research_gradient_boosting_probability * 100).toFixed(1)}% · LR ${(a.research_logistic_regression_probability * 100).toFixed(1)}% (Research Only)`
                          : formatPredictionStatusLabel(a.prediction_status)}
                      </td>
                      <td>
                        <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                          <Link
                            to={`/staff/assessments/${a.id}`}
                            className="btn btn-secondary btn-sm"
                          >
                            View
                          </Link>
                          {(a.assessment_status === "DRAFT" ||
                            a.assessment_status === "VALIDATED") &&
                            !a.archived_at && (
                            <Link
                              to={`/staff/assessments/new?draftId=${a.id}`}
                              className="btn btn-primary btn-sm"
                            >
                              Resume
                            </Link>
                          )}
                          {!a.archived_at ? (
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={async () => {
                                if (!window.confirm("Archive this assessment from active history? Finalized records remain preserved.")) return;
                                await archiveAssessment(a.id);
                                setNotice("Assessment archived from active history.");
                                reloadList();
                              }}
                            >
                              Archive
                            </Button>
                          ) : (
                            <Button
                              size="sm"
                              variant="primary"
                              onClick={async () => {
                                await restoreAssessment(a.id);
                                setNotice("Assessment restored to active history.");
                                reloadList();
                              }}
                            >
                              Restore
                            </Button>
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
