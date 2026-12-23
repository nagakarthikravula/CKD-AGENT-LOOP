import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Download, Eye, FileText } from "lucide-react";

import { ExplainabilityPanel } from "../components/ExplainabilityPanel";
import { AlertBanner, Button, StateNotice, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  ApiClientError,
  cancelAssessment,
  fetchReportPdfBlob,
  generateAssessmentReport,
  getAssessmentExplanations,
  getAssessmentResults,
} from "../services/api";
import type {
  AssessmentReportRecord,
  AssessmentResultResponse,
  ExplanationAvailabilityResponse,
} from "../types/clinical";

export function AssessmentDetailPage() {
  const { assessmentId = "" } = useParams();
  const [results, setResults] = useState<AssessmentResultResponse | null>(null);
  const [explanations, setExplanations] =
    useState<ExplanationAvailabilityResponse | null>(null);
  const [generatedReport, setGeneratedReport] =
    useState<AssessmentReportRecord | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reportError, setReportError] = useState("");
  const [busy, setBusy] = useState(false);
  const [generating, setGenerating] = useState(false);

  useEffect(() => {
    let active = true;
    Promise.all([
      getAssessmentResults(assessmentId),
      getAssessmentExplanations(assessmentId),
    ])
      .then(([resData, expData]) => {
        if (active) {
          setResults(resData);
          setExplanations(expData);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to load assessment results."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [assessmentId]);

  async function handleCancel() {
    if (!results) return;
    setBusy(true);
    setError("");
    try {
      await cancelAssessment(results.assessment_id);
      const [refreshed, exp] = await Promise.all([
        getAssessmentResults(results.assessment_id),
        getAssessmentExplanations(results.assessment_id),
      ]);
      setResults(refreshed);
      setExplanations(exp);
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : "Failed to cancel assessment."
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleGenerateReport() {
    if (!results) return;
    setGenerating(true);
    setReportError("");
    try {
      const report = await generateAssessmentReport(results.assessment_id);
      setGeneratedReport(report);
    } catch (err) {
      setReportError(
        err instanceof ApiClientError ? err.message : "Failed to generate PDF report."
      );
    } finally {
      setGenerating(false);
    }
  }

  async function handleDownloadReport(reportId: string) {
    setReportError("");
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
      setReportError(
        err instanceof ApiClientError ? err.message : "Failed to download PDF report."
      );
    }
  }

  return (
    <AppShellLayout title="Assessment Results & Review">
      {loading && (
        <StateNotice
          loading
          title="Loading assessment results"
          message="Retrieving finalized assessment snapshot and explanation status..."
        />
      )}

      {!loading && error && <AlertBanner tone="error">{error}</AlertBanner>}

      {!loading && results && (
        <>
          <div className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">Assessment {results.assessment_id}</h2>
                <span style={{ fontSize: "0.84rem", color: "var(--color-text-muted)" }}>
                  Schema: {results.input_schema_version} · Cutoff:{" "}
                  {new Date(results.assessment_cutoff_at).toLocaleString()} · Staff:{" "}
                  {results.responsible_staff_name ?? "—"}
                </span>
              </div>
              <StatusBadge
                tone={
                  results.assessment_status === "SUBMITTED_AWAITING_MODEL"
                    ? "info"
                    : results.assessment_status === "CANCELLED"
                      ? "danger"
                      : "warning"
                }
              >
                {results.assessment_status}
              </StatusBadge>
            </div>

            <AlertBanner tone="warning">{results.status_notice}</AlertBanner>

            <div className="grid-two-col" style={{ marginBottom: "18px" }}>
              <div className="card" style={{ background: "var(--color-bg)" }}>
                <h4 style={{ margin: "0 0 8px", color: "var(--color-primary)" }}>
                  Captured Snapshot Patient
                </h4>
                {results.snapshot_available && results.snapshot_patient ? (
                  <div style={{ display: "grid", gap: "4px", fontSize: "0.9rem" }}>
                    <div><strong>Code:</strong> {results.snapshot_patient.patient_code}</div>
                    <div><strong>Age (at snapshot):</strong> {results.snapshot_patient.synthetic_age_years ?? "Not recorded"}</div>
                    <div><strong>Sex (at snapshot):</strong> {results.snapshot_patient.synthetic_sex ?? "Not recorded"}</div>
                    <div><strong>Notes:</strong> {results.clinical_notes ?? "—"}</div>
                  </div>
                ) : (
                  <p style={{ margin: 0, color: "var(--color-text-muted)", fontSize: "0.9rem" }}>
                    No validated snapshot captured for this assessment state.
                  </p>
                )}
              </div>

              <div className="card" style={{ background: "var(--color-bg)" }}>
                <h4 style={{ margin: "0 0 8px", color: "var(--color-primary)" }}>
                  Current Patient Record
                </h4>
                <div style={{ display: "grid", gap: "4px", fontSize: "0.9rem" }}>
                  <div><strong>Name:</strong> {results.current_patient.display_name} ({results.current_patient.patient_code})</div>
                  <div><strong>Current Age:</strong> {results.current_patient.synthetic_age_years ?? "Not recorded"}</div>
                  <div><strong>Current Sex:</strong> {results.current_patient.synthetic_sex ?? "Not recorded"}</div>
                  <div>
                    <strong>Status:</strong>{" "}
                    {results.current_patient.is_active ? "Active" : "Archived"}
                  </div>
                </div>
              </div>
            </div>

            <h4 style={{ margin: "0 0 10px", color: "var(--color-primary)" }}>
              Recorded Clinical Observations (Finalized Snapshot)
            </h4>
            {results.snapshot_observations.length === 0 ? (
              <p style={{ color: "var(--color-text-muted)", marginTop: 0 }}>
                No snapshot observations available for this assessment.
              </p>
            ) : (
              <div className="table-wrap" style={{ marginBottom: "18px" }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Parameter</th>
                      <th>Observed At</th>
                      <th>Value</th>
                      <th>Unit</th>
                    </tr>
                  </thead>
                  <tbody>
                    {results.snapshot_observations.map((obs) => (
                      <tr key={obs.id}>
                        <td><code>{obs.observation_type}</code></td>
                        <td>{new Date(obs.observed_at).toLocaleString()}</td>
                        <td>
                          {obs.is_missing || obs.numeric_value === null ? (
                            <StatusBadge tone="warning">Not recorded</StatusBadge>
                          ) : (
                            obs.numeric_value
                          )}
                        </td>
                        <td>{obs.unit ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {reportError && <AlertBanner tone="error">{reportError}</AlertBanner>}

            {generatedReport && (
              <AlertBanner tone="success">
                PDF report generated (ID: <code>{generatedReport.id}</code>, v{generatedReport.report_version}).
                <div style={{ display: "flex", gap: "8px", marginTop: "8px", flexWrap: "wrap" }}>
                  <Link
                    to={`/staff/reports/${generatedReport.id}`}
                    className="btn btn-secondary btn-sm"
                  >
                    <Eye size={14} /> Preview Report
                  </Link>
                  <Button
                    size="sm"
                    onClick={() => void handleDownloadReport(generatedReport.id)}
                  >
                    <Download size={14} /> Download PDF
                  </Button>
                </div>
              </AlertBanner>
            )}

            <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
              <Link to="/staff/assessments" className="btn btn-secondary btn-sm">
                Assessment History
              </Link>
              <Link
                to={`/staff/patients/${results.patient_id}`}
                className="btn btn-secondary btn-sm"
              >
                Patient Profile
              </Link>
              <Link to="/staff/reports" className="btn btn-secondary btn-sm">
                Reports History
              </Link>

              {results.report_eligible && (
                <Button
                  size="sm"
                  onClick={() => void handleGenerateReport()}
                  disabled={generating}
                >
                  <FileText size={14} />
                  {generating ? "Generating PDF..." : "Generate PDF Report"}
                </Button>
              )}

              {(results.assessment_status === "DRAFT" ||
                results.assessment_status === "VALIDATED") && (
                <>
                  <Link
                    to={`/staff/assessments/new?draftId=${results.assessment_id}`}
                    className="btn btn-primary btn-sm"
                  >
                    Resume Draft
                  </Link>
                  <Button
                    size="sm"
                    variant="danger"
                    onClick={() => void handleCancel()}
                    disabled={busy}
                  >
                    Cancel Draft
                  </Button>
                </>
              )}
            </div>
          </div>

          {explanations && <ExplainabilityPanel explanations={explanations} />}
        </>
      )}
    </AppShellLayout>
  );
}
