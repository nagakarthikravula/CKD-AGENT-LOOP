import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Download } from "lucide-react";

import { AlertBanner, Button, StateNotice, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  ApiClientError,
  fetchReportPdfBlob,
  getReportMetadata,
} from "../services/api";
import type { AssessmentReportRecord } from "../types/clinical";

export function ReportPreviewPage() {
  const { reportId = "" } = useParams();
  const [report, setReport] = useState<AssessmentReportRecord | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    let createdUrl: string | null = null;

    Promise.all([
      getReportMetadata(reportId),
      fetchReportPdfBlob(reportId, "preview"),
    ])
      .then(([meta, pdf]) => {
        if (!active) return;
        createdUrl = URL.createObjectURL(pdf.blob);
        setReport(meta);
        setPreviewUrl(createdUrl);
        setError("");
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to load report preview."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      if (createdUrl) {
        URL.revokeObjectURL(createdUrl);
      }
    };
  }, [reportId]);

  async function handleDownload() {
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
    <AppShellLayout title="Report Preview">
      {loading && (
        <StateNotice loading title="Loading PDF preview" message="Retrieving authorized synthetic assessment report..." />
      )}

      {!loading && error && <AlertBanner tone="error">{error}</AlertBanner>}

      {!loading && report && (
        <div className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">
                Report {report.id} (v{report.report_version})
              </h3>
              <span style={{ fontSize: "0.84rem", color: "var(--color-text-muted)" }}>
                Patient: {report.patient_code} · Template: {report.template_version} · Size:{" "}
                {report.content_size_bytes} bytes
              </span>
            </div>
            <StatusBadge tone="success">{report.lifecycle_status}</StatusBadge>
          </div>

          <div style={{ display: "grid", gap: "4px", fontSize: "0.84rem", marginBottom: "14px", color: "var(--color-text-muted)" }}>
            <div><strong>PDF SHA-256:</strong> <code>{report.content_sha256}</code></div>
            <div><strong>Snapshot SHA-256:</strong> <code>{report.assessment_snapshot_sha256}</code></div>
          </div>

          <div style={{ display: "flex", gap: "10px", marginBottom: "16px", flexWrap: "wrap" }}>
            <Link to="/staff/reports" className="btn btn-secondary btn-sm">
              Back to Reports
            </Link>
            <Link
              to={`/staff/assessments/${report.assessment_id}/results`}
              className="btn btn-secondary btn-sm"
            >
              View Assessment Results
            </Link>
            <Button size="sm" onClick={() => void handleDownload()}>
              <Download size={14} /> Download PDF
            </Button>
          </div>

          {previewUrl && (
            <iframe
              title={`Assessment Report ${report.id} Preview`}
              src={previewUrl}
              style={{
                width: "100%",
                height: "640px",
                border: "1px solid var(--color-border)",
                borderRadius: "var(--radius-sm)",
              }}
            />
          )}
        </div>
      )}
    </AppShellLayout>
  );
}
