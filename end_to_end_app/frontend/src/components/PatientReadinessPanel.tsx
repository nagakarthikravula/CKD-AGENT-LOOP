import { Link } from "react-router-dom";

import { AlertBanner, Button, StatusBadge } from "./ui/Primitives";
import type { AssessmentPreparationResponse, RecordQualityCategory } from "../types/clinical";

function qualityTone(category: RecordQualityCategory): "success" | "warning" | "danger" {
  if (category === "RECORDS_AVAILABLE") return "success";
  if (category === "RECORDS_REQUIRE_REVIEW") return "warning";
  return "danger";
}

function qualityHeading(category: RecordQualityCategory): string {
  switch (category) {
    case "RECORDS_AVAILABLE":
      return "Records Available";
    case "RECORDS_REQUIRE_REVIEW":
      return "Clinical Records Require Review";
    case "NO_CLINICAL_RECORDS":
      return "No Previous Observations Recorded";
    case "CLINICAL_INFORMATION_INCOMPLETE":
      return "Clinical Information Incomplete";
  }
}

export function PatientReadinessPanel({
  preparation,
  isActive,
  onEditDetails,
  onRecordObservations,
}: {
  preparation: AssessmentPreparationResponse | null;
  isActive: boolean;
  onEditDetails: () => void;
  onRecordObservations: () => void;
}) {
  if (!preparation) return null;

  const { patient, historical_summary: hist, record_quality: rq } = preparation;
  const detailsComplete =
    patient.synthetic_age_years !== null &&
    Boolean(patient.synthetic_sex) &&
    patient.display_name.trim().length >= 2;
  const historyRecorded =
    patient.diabetes_history !== "UNKNOWN" || patient.hypertension_history !== "UNKNOWN";

  return (
    <section className="card" style={{ marginBottom: "20px" }} aria-label="Patient Assessment Readiness">
      <div className="card-header" style={{ flexWrap: "wrap", gap: "10px" }}>
        <div>
          <h3 className="card-title" style={{ margin: 0 }}>
            Patient Assessment Readiness
          </h3>
          <p className="muted-text" style={{ margin: "4px 0 0", fontSize: "0.88rem" }}>
            {rq.summary_message}
          </p>
        </div>
        <StatusBadge tone={qualityTone(rq.category)}>{qualityHeading(rq.category)}</StatusBadge>
      </div>

      <div
        className="form-grid-equal"
        style={{ marginBottom: "12px", fontSize: "0.9rem" }}
      >
        <div>
          <strong>Patient Details:</strong>{" "}
          {detailsComplete ? "Patient details complete." : "Patient details incomplete."}
        </div>
        <div>
          <strong>Registration Status:</strong>{" "}
          {patient.registration_status === "COMPLETE" ? "Complete" : "Incomplete"}
        </div>
        <div>
          <strong>Medical History:</strong>{" "}
          {historyRecorded
            ? `Diabetes: ${patient.diabetes_history}, Hypertension: ${patient.hypertension_history}`
            : "Medical history recorded as Unknown."}
        </div>
        <div>
          <strong>Clinical Observations:</strong>{" "}
          {hist.total_observations_as_of_cutoff > 0
            ? `${hist.total_observations_as_of_cutoff} recorded (Latest: ${
                hist.latest_observed_at
                  ? new Date(hist.latest_observed_at).toLocaleDateString()
                  : "—"
              })`
            : "No previous observations recorded."}
        </div>
      </div>

      {rq.issues.length > 0 && (
        <div className="stack" style={{ gap: "8px", marginBottom: "12px" }}>
          {rq.issues.map((issue, idx) => (
            <AlertBanner key={`${issue.code}-${idx}`} tone={issue.severity === "warning" ? "warning" : "info"}>
              {issue.message}
            </AlertBanner>
          ))}
        </div>
      )}

      <AlertBanner tone="info">
        <strong>Prediction eligibility has not yet been established.</strong>{" "}
        {rq.model_eligibility_notice}
      </AlertBanner>

      <div style={{ display: "flex", gap: "10px", flexWrap: "wrap", marginTop: "12px" }}>
        {isActive && (
          <>
            <Button size="sm" variant="secondary" onClick={onEditDetails}>
              Edit Patient Details
            </Button>
            <Button size="sm" variant="secondary" onClick={onRecordObservations}>
              Record Clinical Observations
            </Button>
            <Link
              to={`/staff/assessments/new?patientId=${patient.id}`}
              className="btn btn-primary btn-sm"
            >
              Start New Assessment
            </Link>
          </>
        )}
        <Link to={`/staff/trends?patientId=${patient.id}`} className="btn btn-secondary btn-sm">
          Review Clinical History
        </Link>
      </div>
    </section>
  );
}
