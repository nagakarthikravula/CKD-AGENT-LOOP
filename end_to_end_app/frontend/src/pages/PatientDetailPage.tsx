import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { Activity, Archive, Edit3, FilePlus2, RotateCcw, TrendingUp } from "lucide-react";

import { BulkObservationForm } from "../components/BulkObservationForm";
import { PatientReadinessPanel } from "../components/PatientReadinessPanel";
import {
  AlertBanner,
  Button,
  ModalDialog,
  StateNotice,
  StatusBadge,
  TextField,
} from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  ApiClientError,
  getAssessments,
  getObservationCatalog,
  getPatientAssessmentPreparation,
  getPatientObservations,
  getPatientSummary,
  updatePatient,
  updatePatientStatus,
} from "../services/api";
import { formatISTDateTime } from "../utils/datetime";
import { validatePatientAge, validatePatientName } from "../utils/patientValidation";
import type {
  AssessmentPreparationResponse,
  AssessmentRecord,
  ObservationCatalogItem,
  ObservationRecord,
  PatientSummaryResponse,
  SyntheticSex,
} from "../types/clinical";

export function PatientDetailPage() {
  const { patientId = "" } = useParams();
  const [summary, setSummary] = useState<PatientSummaryResponse | null>(null);
  const [preparation, setPreparation] = useState<AssessmentPreparationResponse | null>(null);
  const [observations, setObservations] = useState<ObservationRecord[]>([]);
  const [assessments, setAssessments] = useState<AssessmentRecord[]>([]);
  const [catalog, setCatalog] = useState<ObservationCatalogItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Edit modal
  const [editOpen, setEditOpen] = useState(false);
  const [editName, setEditName] = useState("");
  const [editAge, setEditAge] = useState("");
  const [editSex, setEditSex] = useState<SyntheticSex | "">("");
  const [editBusy, setEditBusy] = useState(false);
  const [editErr, setEditErr] = useState("");

  // Archive / restore modal
  const [lifecycleBusy, setLifecycleBusy] = useState(false);

  // Observation modal
  const [obsOpen, setObsOpen] = useState(false);

  // Patient status action modal
  const [statusAction, setStatusAction] = useState<
    "mark_inactive" | "reactivate" | "confirm_monitoring" | "archive" | "restore" | null
  >(null);
  const [statusReason, setStatusReason] = useState("");

  const loadProfile = useCallback(async () => {
    setError("");
    try {
      const [sum, prep, obsRes, asmRes, cat] = await Promise.all([
        getPatientSummary(patientId),
        getPatientAssessmentPreparation(patientId),
        getPatientObservations(patientId),
        getAssessments({ patient_id: patientId, limit: 20 }),
        getObservationCatalog(),
      ]);
      setSummary(sum);
      setPreparation(prep);
      setObservations(obsRes.items);
      setAssessments(asmRes.items);
      setCatalog(cat);
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : "Failed to load patient profile."
      );
    } finally {
      setLoading(false);
    }
  }, [patientId]);

  useEffect(() => {
    let active = true;
    Promise.all([
      getPatientSummary(patientId),
      getPatientAssessmentPreparation(patientId),
      getPatientObservations(patientId),
      getAssessments({ patient_id: patientId, limit: 20 }),
      getObservationCatalog(),
    ])
      .then(([sum, prep, obsRes, asmRes, cat]) => {
        if (active) {
          setSummary(sum);
          setPreparation(prep);
          setObservations(obsRes.items);
          setAssessments(asmRes.items);
          setCatalog(cat);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to load patient profile."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [patientId]);

  function openEditModal() {
    if (!summary) return;
    setEditName(summary.patient.display_name);
    setEditAge(
      summary.patient.synthetic_age_years !== null
        ? String(summary.patient.synthetic_age_years)
        : ""
    );
    setEditSex(summary.patient.synthetic_sex ?? "");
    setEditErr("");
    setEditOpen(true);
  }

  async function handleSaveEdit(event: FormEvent) {
    event.preventDefault();
    setEditErr("");
    const nameErr = validatePatientName(editName);
    if (nameErr) {
      setEditErr(nameErr);
      document.getElementById("edit-patient-name")?.focus();
      return;
    }
    const cleaned = editName.trim().replace(/\s+/g, " ");
    let parsedAge: number | undefined;
    if (editAge.trim() !== "") {
      const ageErr = validatePatientAge(editAge);
      if (ageErr) {
        setEditErr(ageErr);
        document.getElementById("edit-patient-age")?.focus();
        return;
      }
      parsedAge = Number(editAge);
    }

    setEditBusy(true);
    try {
      await updatePatient(patientId, {
        display_name: cleaned,
        synthetic_age_years: parsedAge,
        synthetic_sex: editSex || undefined,
      });
      setEditOpen(false);
      setNotice("Patient details updated.");
      await loadProfile();
    } catch (err) {
      setEditErr(err instanceof ApiClientError ? err.message : "Update failed.");
    } finally {
      setEditBusy(false);
    }
  }

  async function handleLifecycleConfirm() {
    if (!summary || !statusAction) return;
    if ((statusAction === "mark_inactive" || statusAction === "archive") && statusReason.trim().length < 3) {
      setError("Please enter a brief reason (at least 3 characters).");
      return;
    }
    setLifecycleBusy(true);
    setError("");
    setNotice("");
    try {
      await updatePatientStatus(patientId, {
        action: statusAction,
        reason: statusReason.trim() || undefined,
      });
      const msgMap: Record<string, string> = {
        archive: "Patient archived. Historical records remain preserved.",
        restore: "Patient restored to active status.",
        mark_inactive: "Patient marked inactive for follow-up review.",
        reactivate: "Patient reactivated to active monitoring.",
        confirm_monitoring: "Continued monitoring confirmed.",
      };
      setNotice(msgMap[statusAction] || "Patient status updated.");
      setStatusAction(null);
      setStatusReason("");
      await loadProfile();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Unable to update patient status.");
      setStatusAction(null);
    } finally {
      setLifecycleBusy(false);
    }
  }

  const patient = summary?.patient;

  return (
    <AppShellLayout title="Patient Profile">
      {loading && (
        <StateNotice
          loading
          title="Loading patient profile"
          message="Retrieving patient details, longitudinal observations, and assessments..."
        />
      )}

      {!loading && error && <AlertBanner tone="error">{error}</AlertBanner>}
      {notice && <AlertBanner tone="success">{notice}</AlertBanner>}

      {!loading && summary && patient && (
        <>
          <div className="card" style={{ marginBottom: "20px" }}>
            <div className="card-header">
              <div>
                <h2 style={{ margin: "0 0 4px", color: "var(--color-primary)" }}>
                  {patient.display_name} ({patient.patient_code})
                </h2>
                <span style={{ fontSize: "0.86rem", color: "var(--color-text-muted)" }}>
                  Age: {patient.synthetic_age_years ?? "Unspecified"} · Sex:{" "}
                  {patient.synthetic_sex ?? "Unspecified"} · Diabetes: {patient.diabetes_history ?? "UNKNOWN"} · Hypertension:{" "}
                  {patient.hypertension_history ?? "UNKNOWN"} · Observations:{" "}
                  {summary.observation_count} · Assessments: {summary.assessment_count}
                </span>
                <div style={{ fontSize: "0.82rem", color: "var(--color-text-muted)", marginTop: "4px" }}>
                  Last Meaningful Activity:{" "}
                  {patient.last_meaningful_activity_at
                    ? formatISTDateTime(patient.last_meaningful_activity_at)
                    : "Not recorded"}
                  {patient.days_since_last_activity !== null &&
                    patient.days_since_last_activity !== undefined && (
                      <span> ({patient.days_since_last_activity} days ago)</span>
                    )}
                </div>
              </div>
              <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                <StatusBadge
                  tone={
                    (patient.operational_status ?? (patient.is_active ? "ACTIVE" : "ARCHIVED")) === "ACTIVE"
                      ? "success"
                      : (patient.operational_status ?? "ACTIVE") === "INACTIVE"
                      ? "warning"
                      : "info"
                  }
                >
                  {(patient.operational_status ?? (patient.is_active ? "ACTIVE" : "ARCHIVED")) === "ACTIVE"
                    ? "Active"
                    : patient.operational_status === "INACTIVE"
                    ? "Inactive"
                    : "Archived"}
                </StatusBadge>
                {patient.inactivity_review_required && (
                  <StatusBadge tone="warning">Review required</StatusBadge>
                )}
                {patient.registration_status === "INCOMPLETE" && (
                  <StatusBadge tone="info">Incomplete registration</StatusBadge>
                )}
              </div>
            </div>

            {patient.registration_status === "INCOMPLETE" && patient.is_active && (
              <AlertBanner tone="warning">
                Registration is incomplete (missing: {(patient.missing_registration_fields ?? []).join(", ") || "baseline parameters"}).{" "}
                <Link to={`/staff/patients/new?resume=${patient.id}`} style={{ fontWeight: 600 }}>
                  Resume &amp; Complete Registration
                </Link>
              </AlertBanner>
            )}

            <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
              {patient.is_active && (
                <>
                  <Button size="sm" variant="secondary" onClick={openEditModal}>
                    <Edit3 size={14} /> Edit Patient Details
                  </Button>
                  <Button size="sm" onClick={() => setObsOpen(true)}>
                    <Activity size={14} /> Record Observations
                  </Button>
                  <Link
                    to={`/staff/assessments/new?patientId=${patient.id}`}
                    className="btn btn-primary btn-sm"
                  >
                    <FilePlus2 size={14} /> New Assessment
                  </Link>
                </>
              )}
              <Link
                to={`/staff/trends?patientId=${patient.id}`}
                className="btn btn-secondary btn-sm"
              >
                <TrendingUp size={14} /> Health Trends
              </Link>
              {patient.is_active ? (
                <>
                  {(patient.operational_status ?? "ACTIVE") === "ACTIVE" ? (
                    <>
                      {patient.inactivity_review_required && (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => {
                            setStatusReason("");
                            setStatusAction("confirm_monitoring");
                          }}
                        >
                          Confirm Monitoring
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          setStatusReason("");
                          setStatusAction("mark_inactive");
                        }}
                      >
                        Mark Inactive
                      </Button>
                    </>
                  ) : (
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={() => {
                        setStatusReason("");
                        setStatusAction("reactivate");
                      }}
                    >
                      Reactivate Patient
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="danger"
                    onClick={() => {
                      setStatusReason("");
                      setStatusAction("archive");
                    }}
                  >
                    <Archive size={14} /> Archive Patient
                  </Button>
                </>
              ) : (
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => {
                    setStatusReason("");
                    setStatusAction("restore");
                  }}
                >
                  <RotateCcw size={14} /> Restore Patient
                </Button>
              )}
            </div>
          </div>

          <PatientReadinessPanel
            preparation={preparation}
            isActive={patient.is_active}
            onEditDetails={openEditModal}
            onRecordObservations={() => setObsOpen(true)}
          />

          <div className="grid-two-col">
            <section className="card">
              <div className="card-header">
                <h3 className="card-title">Clinical Observations ({observations.length})</h3>
              </div>
              {observations.length === 0 ? (
                <p style={{ color: "var(--color-text-muted)", margin: 0 }}>
                  No clinical observations recorded yet.
                </p>
              ) : (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Parameter</th>
                        <th>Value</th>
                        <th>Unit</th>
                        <th>Observed At</th>
                      </tr>
                    </thead>
                    <tbody>
                      {observations.slice(0, 20).map((obs) => (
                        <tr key={obs.id}>
                          <td><code>{obs.observation_type}</code></td>
                          <td>
                            {obs.is_missing ? (
                              <StatusBadge tone="warning">Not recorded</StatusBadge>
                            ) : (
                              <>
                                {obs.numeric_value}
                                {obs.original_value != null &&
                                  obs.original_unit &&
                                  obs.original_unit !== obs.unit && (
                                    <span className="muted-text" style={{ fontSize: "0.78rem", marginLeft: "4px" }}>
                                      (entered {obs.original_value} {obs.original_unit})
                                    </span>
                                  )}
                              </>
                            )}
                          </td>
                          <td>{obs.unit ?? "—"}</td>
                          <td>{formatISTDateTime(obs.observed_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="card">
              <div className="card-header">
                <h3 className="card-title">Assessment History ({assessments.length})</h3>
              </div>
              {assessments.length === 0 ? (
                <p style={{ color: "var(--color-text-muted)", margin: 0 }}>
                  No assessments recorded for this patient.
                </p>
              ) : (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Status</th>
                        <th>Prediction</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {assessments.map((a) => (
                        <tr key={a.id}>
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
                          <td>
                            <Link
                              to={`/staff/assessments/${a.id}`}
                              className="btn btn-secondary btn-sm"
                            >
                              View
                            </Link>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>
        </>
      )}

      <ModalDialog
        open={editOpen}
        title="Edit Patient Details"
        onClose={() => setEditOpen(false)}
      >
        {editErr && <AlertBanner tone="error">{editErr}</AlertBanner>}
        <form onSubmit={(e) => void handleSaveEdit(e)} noValidate>
          <TextField
            id="edit-patient-name"
            label="Patient Name"
            value={editName}
            onChange={(e) => setEditName(e.target.value)}
            disabled={editBusy}
          />
          <TextField
            id="edit-patient-age"
            label="Age (Years)"
            type="number"
            min={0}
            max={120}
            value={editAge}
            onChange={(e) => setEditAge(e.target.value)}
            disabled={editBusy}
          />
          <div className="form-field">
            <label className="form-label" htmlFor="edit-patient-sex">
              Sex
            </label>
            <select
              id="edit-patient-sex"
              className="form-select"
              value={editSex}
              onChange={(e) => setEditSex(e.target.value as SyntheticSex | "")}
              disabled={editBusy}
            >
              <option value="">Unspecified</option>
              <option value="FEMALE">FEMALE</option>
              <option value="MALE">MALE</option>
              <option value="OTHER">OTHER</option>
              <option value="UNKNOWN">UNKNOWN</option>
            </select>
          </div>
          <div className="modal-actions">
            <Button type="button" variant="secondary" onClick={() => setEditOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={editBusy}>
              {editBusy ? "Saving..." : "Save Changes"}
            </Button>
          </div>
        </form>
      </ModalDialog>

      <ModalDialog
        open={Boolean(statusAction)}
        title={
          statusAction === "archive"
            ? "Confirm Archive Patient"
            : statusAction === "restore"
            ? "Confirm Restore Patient"
            : statusAction === "mark_inactive"
            ? "Mark Patient Inactive"
            : statusAction === "reactivate"
            ? "Reactivate Patient"
            : "Confirm Continued Monitoring"
        }
        onClose={() => setStatusAction(null)}
      >
        <p style={{ marginTop: 0 }}>
          {statusAction === "archive"
            ? `Archive ${patient?.patient_code}? Archived patients are excluded from ordinary clinical workflows, and all historical records remain preserved.`
            : statusAction === "restore"
            ? `Restore ${patient?.patient_code} to active status?`
            : statusAction === "mark_inactive"
            ? `Mark ${patient?.patient_code} as inactive? Historical records and follow-up access remain preserved.`
            : statusAction === "reactivate"
            ? `Reactivate ${patient?.patient_code} to active monitoring?`
            : `Confirm continued active monitoring for ${patient?.patient_code}?`}
        </p>
        {(statusAction === "mark_inactive" || statusAction === "archive") && (
          <div className="form-field">
            <label htmlFor="patient-status-reason" className="form-label">
              Reason <strong style={{ color: "#b91c1c" }}>*</strong>
            </label>
            <input
              id="patient-status-reason"
              className="form-input"
              value={statusReason}
              onChange={(e) => setStatusReason(e.target.value)}
              placeholder="Enter reason for status change"
            />
          </div>
        )}
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setStatusAction(null)}>
            Cancel
          </Button>
          <Button
            variant={statusAction === "archive" ? "danger" : "primary"}
            onClick={() => void handleLifecycleConfirm()}
            disabled={lifecycleBusy}
          >
            Confirm
          </Button>
        </div>
      </ModalDialog>

      <ModalDialog
        open={obsOpen}
        title="Record Clinical Observations"
        onClose={() => setObsOpen(false)}
        wide
      >
        <div style={{ maxHeight: "76vh", overflowY: "auto", paddingRight: "6px" }}>
          <BulkObservationForm
            patientId={patientId}
            catalog={catalog}
            onSaved={async () => {
              setObsOpen(false);
              setNotice("Clinical observations recorded.");
              await loadProfile();
            }}
          />
        </div>
      </ModalDialog>
    </AppShellLayout>
  );
}
