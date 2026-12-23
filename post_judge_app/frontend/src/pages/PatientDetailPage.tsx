import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { Activity, Archive, Edit3, FilePlus2, RotateCcw, TrendingUp } from "lucide-react";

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
  archivePatient,
  createPatientObservation,
  getAssessments,
  getObservationCatalog,
  getPatientObservations,
  getPatientSummary,
  restorePatient,
  updatePatient,
} from "../services/api";
import type {
  AssessmentRecord,
  ObservationCatalogItem,
  ObservationRecord,
  PatientSummaryResponse,
  SyntheticSex,
} from "../types/clinical";

export function PatientDetailPage() {
  const { patientId = "" } = useParams();
  const [summary, setSummary] = useState<PatientSummaryResponse | null>(null);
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
  const [lifecycleOpen, setLifecycleOpen] = useState(false);
  const [lifecycleBusy, setLifecycleBusy] = useState(false);

  // Observation modal
  const [obsOpen, setObsOpen] = useState(false);
  const [obsType, setObsType] = useState("serum_creatinine");
  const [obsDate, setObsDate] = useState(() => new Date().toISOString().slice(0, 16));
  const [obsValue, setObsValue] = useState("");
  const [obsMissing, setObsMissing] = useState(false);
  const [obsReview, setObsReview] = useState(false);
  const [obsBusy, setObsBusy] = useState(false);
  const [obsErr, setObsErr] = useState("");

  const loadProfile = useCallback(async () => {
    setError("");
    try {
      const [sum, obsRes, asmRes, cat] = await Promise.all([
        getPatientSummary(patientId),
        getPatientObservations(patientId),
        getAssessments({ patient_id: patientId, limit: 20 }),
        getObservationCatalog(),
      ]);
      setSummary(sum);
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
      getPatientObservations(patientId),
      getAssessments({ patient_id: patientId, limit: 20 }),
      getObservationCatalog(),
    ])
      .then(([sum, obsRes, asmRes, cat]) => {
        if (active) {
          setSummary(sum);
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
    const cleaned = editName.trim();
    if (cleaned.length < 2) {
      setEditErr("Display name must be at least 2 characters.");
      return;
    }
    let parsedAge: number | undefined;
    if (editAge.trim() !== "") {
      parsedAge = Number(editAge);
      if (!Number.isInteger(parsedAge) || parsedAge < 0 || parsedAge > 120) {
        setEditErr("Age must be a whole number between 0 and 120.");
        return;
      }
    }

    setEditBusy(true);
    try {
      await updatePatient(patientId, {
        display_name: cleaned,
        synthetic_age_years: parsedAge,
        synthetic_sex: editSex || undefined,
      });
      setEditOpen(false);
      setNotice("Patient demographics updated.");
      await loadProfile();
    } catch (err) {
      setEditErr(err instanceof ApiClientError ? err.message : "Update failed.");
    } finally {
      setEditBusy(false);
    }
  }

  async function handleLifecycleConfirm() {
    if (!summary) return;
    setLifecycleBusy(true);
    setError("");
    try {
      if (summary.patient.is_active) {
        await archivePatient(patientId);
        setNotice("Patient archived. Historical records remain preserved.");
      } else {
        await restorePatient(patientId);
        setNotice("Patient restored to active status.");
      }
      setLifecycleOpen(false);
      await loadProfile();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Lifecycle update failed.");
      setLifecycleOpen(false);
    } finally {
      setLifecycleBusy(false);
    }
  }

  const selectedCatalogItem = catalog.find((c) => c.observation_type === obsType);

  function handleValidateObservationForm(event: FormEvent) {
    event.preventDefault();
    setObsErr("");
    if (!obsDate) {
      setObsErr("Observation date and time are required.");
      return;
    }
    if (!obsMissing) {
      const num = Number(obsValue);
      if (obsValue.trim() === "" || !Number.isFinite(num) || num < 0) {
        setObsErr("Enter a valid non-negative measurement value, or mark as missing.");
        return;
      }
    }
    setObsReview(true);
  }

  async function handleSubmitObservation() {
    if (!selectedCatalogItem) return;
    setObsBusy(true);
    setObsErr("");
    try {
      await createPatientObservation(patientId, {
        observation_type: obsType,
        observed_at: new Date(obsDate).toISOString(),
        numeric_value: obsMissing ? null : Number(obsValue),
        is_missing: obsMissing,
        unit: selectedCatalogItem.unit,
      });
      setObsOpen(false);
      setObsReview(false);
      setObsValue("");
      setObsMissing(false);
      setNotice("Clinical observation recorded.");
      await loadProfile();
    } catch (err) {
      setObsErr(
        err instanceof ApiClientError ? err.message : "Failed to save observation."
      );
      setObsReview(false);
    } finally {
      setObsBusy(false);
    }
  }

  const patient = summary?.patient;

  return (
    <AppShellLayout title="Synthetic Patient Profile">
      {loading && (
        <StateNotice
          loading
          title="Loading patient profile"
          message="Retrieving demographics, longitudinal observations, and assessments..."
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
                  Synthetic Age: {patient.synthetic_age_years ?? "Unspecified"} · Sex:{" "}
                  {patient.synthetic_sex ?? "Unspecified"} · Observations:{" "}
                  {summary.observation_count} · Assessments: {summary.assessment_count}
                </span>
              </div>
              <StatusBadge tone={patient.is_active ? "success" : "warning"}>
                {patient.is_active ? "Active" : "Archived"}
              </StatusBadge>
            </div>

            <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
              {patient.is_active && (
                <>
                  <Button size="sm" variant="secondary" onClick={openEditModal}>
                    <Edit3 size={14} /> Edit Demographics
                  </Button>
                  <Button
                    size="sm"
                    onClick={() => {
                      setObsErr("");
                      setObsReview(false);
                      setObsOpen(true);
                    }}
                  >
                    <Activity size={14} /> Record Observation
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
              <Button
                size="sm"
                variant={patient.is_active ? "danger" : "primary"}
                onClick={() => setLifecycleOpen(true)}
              >
                {patient.is_active ? (
                  <>
                    <Archive size={14} /> Archive Patient
                  </>
                ) : (
                  <>
                    <RotateCcw size={14} /> Restore Patient
                  </>
                )}
              </Button>
            </div>
          </div>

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
                              <StatusBadge tone="warning">Missing</StatusBadge>
                            ) : (
                              obs.numeric_value
                            )}
                          </td>
                          <td>{obs.unit ?? "—"}</td>
                          <td>{new Date(obs.observed_at).toLocaleString()}</td>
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
        title="Edit Synthetic Patient Demographics"
        onClose={() => setEditOpen(false)}
      >
        {editErr && <AlertBanner tone="error">{editErr}</AlertBanner>}
        <form onSubmit={(e) => void handleSaveEdit(e)} noValidate>
          <TextField
            id="edit-patient-name"
            label="Synthetic Display Name"
            value={editName}
            onChange={(e) => setEditName(e.target.value)}
            disabled={editBusy}
          />
          <TextField
            id="edit-patient-age"
            label="Synthetic Age (Years)"
            type="number"
            min={0}
            max={120}
            value={editAge}
            onChange={(e) => setEditAge(e.target.value)}
            disabled={editBusy}
          />
          <div className="form-field">
            <label className="form-label" htmlFor="edit-patient-sex">
              Synthetic Sex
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
        open={lifecycleOpen}
        title={patient?.is_active ? "Confirm Archive Patient" : "Confirm Restore Patient"}
        onClose={() => setLifecycleOpen(false)}
      >
        <p style={{ marginTop: 0 }}>
          {patient?.is_active
            ? `Archive ${patient.patient_code}? Archived patients cannot receive new observations or assessments until restored, and all historical records remain preserved.`
            : `Restore ${patient?.patient_code} to active status?`}
        </p>
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setLifecycleOpen(false)}>
            Cancel
          </Button>
          <Button
            variant={patient?.is_active ? "danger" : "primary"}
            onClick={() => void handleLifecycleConfirm()}
            disabled={lifecycleBusy}
          >
            Confirm
          </Button>
        </div>
      </ModalDialog>

      <ModalDialog
        open={obsOpen}
        title="Record Clinical Observation"
        onClose={() => setObsOpen(false)}
      >
        {obsErr && <AlertBanner tone="error">{obsErr}</AlertBanner>}

        {!obsReview ? (
          <form onSubmit={handleValidateObservationForm} noValidate>
            <div className="form-field">
              <label className="form-label" htmlFor="obs-type">
                Clinical Parameter
              </label>
              <select
                id="obs-type"
                className="form-select"
                value={obsType}
                onChange={(e) => setObsType(e.target.value)}
              >
                {catalog.map((c) => (
                  <option key={c.observation_type} value={c.observation_type}>
                    {c.label} ({c.unit})
                  </option>
                ))}
              </select>
            </div>

            <TextField
              id="obs-date"
              label="Observation Date & Time"
              type="datetime-local"
              value={obsDate}
              onChange={(e) => setObsDate(e.target.value)}
            />

            <div className="form-field">
              <label style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "0.9rem" }}>
                <input
                  type="checkbox"
                  checked={obsMissing}
                  onChange={(e) => {
                    setObsMissing(e.target.checked);
                    if (e.target.checked) setObsValue("");
                  }}
                />
                Mark measurement as missing (no value recorded)
              </label>
            </div>

            {!obsMissing && (
              <TextField
                id="obs-value"
                label={`Measured Value (${selectedCatalogItem?.unit ?? ""})`}
                type="number"
                step="any"
                min={0}
                value={obsValue}
                onChange={(e) => setObsValue(e.target.value)}
              />
            )}

            <div className="modal-actions">
              <Button type="button" variant="secondary" onClick={() => setObsOpen(false)}>
                Cancel
              </Button>
              <Button type="submit">Review Observation</Button>
            </div>
          </form>
        ) : (
          <div>
            <AlertBanner tone="info">
              Review the synthetic observation before saving. Historical clinical measurements cannot be silently overwritten.
            </AlertBanner>
            <div style={{ display: "grid", gap: "8px", fontSize: "0.92rem", marginBottom: "14px" }}>
              <div><strong>Parameter:</strong> {selectedCatalogItem?.label}</div>
              <div><strong>Value:</strong> {obsMissing ? "Missing (not recorded)" : `${obsValue} ${selectedCatalogItem?.unit ?? ""}`}</div>
              <div><strong>Observed At:</strong> {new Date(obsDate).toLocaleString()}</div>
            </div>
            <div className="modal-actions">
              <Button variant="secondary" onClick={() => setObsReview(false)} disabled={obsBusy}>
                Back
              </Button>
              <Button onClick={() => void handleSubmitObservation()} disabled={obsBusy}>
                {obsBusy ? "Saving..." : "Confirm & Save"}
              </Button>
            </div>
          </div>
        )}
      </ModalDialog>
    </AppShellLayout>
  );
}
