import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { AlertBanner, Button, StateNotice, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import { ApiClientError, cancelAssessment, getAssessment } from "../services/api";
import type { AssessmentRecord } from "../types/clinical";

export function AssessmentDetailPage() {
  const { assessmentId = "" } = useParams();
  const [assessment, setAssessment] = useState<AssessmentRecord | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    getAssessment(assessmentId)
      .then((res) => {
        if (active) {
          setAssessment(res);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to load assessment."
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
    if (!assessment) return;
    setBusy(true);
    setError("");
    try {
      const updated = await cancelAssessment(assessment.id);
      setAssessment(updated);
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : "Failed to cancel assessment."
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShellLayout title="Assessment Details">
      {loading && (
        <StateNotice loading title="Loading assessment" message="Retrieving saved assessment snapshot..." />
      )}

      {!loading && error && <AlertBanner tone="error">{error}</AlertBanner>}

      {!loading && assessment && (
        <div className="card" style={{ maxWidth: "860px" }}>
          <div className="card-header">
            <div>
              <h3 className="card-title">Assessment {assessment.id}</h3>
              <span style={{ fontSize: "0.84rem", color: "var(--color-text-muted)" }}>
                Schema: {assessment.input_schema_version} · Cutoff:{" "}
                {new Date(assessment.assessment_cutoff_at).toLocaleString()}
              </span>
            </div>
            <StatusBadge
              tone={
                assessment.assessment_status === "SUBMITTED_AWAITING_MODEL"
                  ? "success"
                  : assessment.assessment_status === "CANCELLED"
                    ? "danger"
                    : "warning"
              }
            >
              {assessment.assessment_status}
            </StatusBadge>
          </div>

          <AlertBanner tone="warning">{assessment.status_notice}</AlertBanner>

          <div style={{ display: "grid", gap: "8px", fontSize: "0.92rem", marginBottom: "16px" }}>
            <div><strong>Prediction Status:</strong> {assessment.prediction_status}</div>
            <div><strong>Clinical Notes:</strong> {assessment.clinical_notes ?? "—"}</div>
            <div><strong>Selected Observations:</strong> {assessment.selected_observation_ids.length}</div>
          </div>

          {assessment.input_snapshot && (
            <div style={{ marginBottom: "16px" }}>
              <h4 style={{ margin: "0 0 8px", color: "var(--color-primary)" }}>
                Saved Input Snapshot (Immutable)
              </h4>
              <pre
                style={{
                  background: "var(--color-bg)",
                  border: "1px solid var(--color-border)",
                  borderRadius: "var(--radius-sm)",
                  padding: "12px",
                  overflowX: "auto",
                  fontSize: "0.82rem",
                }}
              >
                {JSON.stringify(assessment.input_snapshot, null, 2)}
              </pre>
            </div>
          )}

          <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
            <Link to="/staff/assessments" className="btn btn-secondary btn-sm">
              Back to History
            </Link>
            {(assessment.assessment_status === "DRAFT" ||
              assessment.assessment_status === "VALIDATED") && (
              <>
                <Link
                  to={`/staff/assessments/new?draftId=${assessment.id}`}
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
      )}
    </AppShellLayout>
  );
}
