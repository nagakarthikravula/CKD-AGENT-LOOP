import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Download, Eye } from "lucide-react";

import { AlertBanner, Button, StateNotice, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  ApiClientError,
  archiveReport,
  fetchReportPdfBlob,
  getReports,
  restoreReport,
} from "../services/api";
import type { AssessmentReportRecord } from "../types/clinical";
import { formatISTDateTime } from "../utils/datetime";

const PAGE_SIZE = 10;

export function ReportsPage() {
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [archivedFilter, setArchivedFilter] = useState<"exclude" | "only" | "all">("exclude");
  const [offset, setOffset] = useState(0);
  const [items, setItems] = useState<AssessmentReportRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  function reloadReports() {
    getReports({
      search: search.trim() || undefined,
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
        setError(err instanceof ApiClientError ? err.message : "Unable to load reports.");
      });
  }

  useEffect(() => {
    let active = true;
    getReports({
      search: search.trim() || undefined,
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
            err instanceof ApiClientError ? err.message : "Failed to load reports."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [search, statusFilter, archivedFilter, offset]);

  async function handleDownload(reportId: string) {
    setError("");
    try {
      const { blob, filename } = await fetchReportPdfBlob(reportId, "download");
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : "Failed to download report."
      );
    }
  }

  return (
    <AppShellLayout title="Assessment Reports">
      <div className="card">
        <div className="toolbar" style={{ justifyContent: "space-between" }}>
          <div style={{ display: "flex", gap: "10px", flexWrap: "wrap", alignItems: "center" }}>
            <input
              type="search"
              className="form-input"
              style={{ width: "280px" }}
              placeholder="Search report ID, assessment ID, or patient..."
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setOffset(0);
              }}
              aria-label="Search assessment reports"
            />
            <select
              className="form-select"
              style={{ width: "170px" }}
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setOffset(0);
              }}
              aria-label="Filter report status"
            >
              <option value="">All Statuses</option>
              <option value="GENERATED">Generated</option>
              <option value="UNAVAILABLE">Unavailable</option>
              <option value="FAILED">Failed</option>
            </select>
            <select
              className="form-select"
              style={{ width: "170px" }}
              value={archivedFilter}
              onChange={(e) => {
                setArchivedFilter(e.target.value as "exclude" | "only" | "all");
                setOffset(0);
              }}
              aria-label="Filter archived reports"
            >
              <option value="exclude">Active Reports</option>
              <option value="only">Archived Only</option>
              <option value="all">All Reports</option>
            </select>
          </div>
          <Link to="/staff/assessments" className="btn btn-secondary btn-sm">
            Assessment History
          </Link>
        </div>

        <AlertBanner tone="info">
          Generated PDF reports record saved assessment information. Automated assessment results are not available at this time.
        </AlertBanner>

        {error && <AlertBanner tone="error">{error}</AlertBanner>}
        {notice && <AlertBanner tone="success">{notice}</AlertBanner>}

        {loading ? (
          <StateNotice loading title="Loading reports" message="Retrieving generated assessment reports..." />
        ) : items.length === 0 ? (
          <StateNotice
            title="No reports found"
            message="Generate a PDF report from any submitted assessment in Assessment History."
          />
        ) : (
          <>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Report ID</th>
                    <th>Patient</th>
                    <th>Version</th>
                    <th>Status</th>
                    <th>Generated At</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((rep) => (
                    <tr key={rep.id}>
                      <td><code>{rep.id.slice(0, 8)}</code></td>
                      <td><strong>{rep.patient_code}</strong></td>
                      <td>v{rep.report_version}</td>
                      <td>
                        <StatusBadge
                          tone={rep.lifecycle_status === "GENERATED" ? "success" : "danger"}
                        >
                          {rep.lifecycle_status}
                        </StatusBadge>
                      </td>
                      <td>{formatISTDateTime(rep.created_at)}</td>
                      <td>
                        <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                          <Link
                            to={`/staff/reports/${rep.id}`}
                            className="btn btn-secondary btn-sm"
                          >
                            <Eye size={14} /> Preview
                          </Link>
                          <Button
                            size="sm"
                            onClick={() => void handleDownload(rep.id)}
                          >
                            <Download size={14} /> Download
                          </Button>
                          {!rep.archived_at ? (
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={async () => {
                                if (!window.confirm("Archive this report from the active list? The PDF file and integrity digest remain preserved.")) return;
                                await archiveReport(rep.id);
                                setNotice("Report archived from active listing.");
                                reloadReports();
                              }}
                            >
                              Archive
                            </Button>
                          ) : (
                            <Button
                              size="sm"
                              variant="primary"
                              onClick={async () => {
                                await restoreReport(rep.id);
                                setNotice("Report restored to active listing.");
                                reloadReports();
                              }}
                            >
                              Restore
                            </Button>
                          )}
                          <Link
                            to={`/staff/assessments/${rep.assessment_id}/results`}
                            className="btn btn-secondary btn-sm"
                          >
                            Assessment
                          </Link>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="toolbar" style={{ marginTop: "14px", marginBottom: 0, justifyContent: "space-between" }}>
              <span style={{ fontSize: "0.86rem", color: "var(--color-text-muted)" }}>
                Showing {items.length} of {total} reports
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
