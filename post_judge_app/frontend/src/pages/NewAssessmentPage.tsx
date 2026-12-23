import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CheckCircle2 } from "lucide-react";

import {
  AlertBanner,
  Button,
  StateNotice,
  StatusBadge,
  TextField,
} from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  ApiClientError,
  createAssessment,
  getAssessment,
  getPatientObservations,
  getPatients,
  submitAssessment,
  updateAssessment,
  validateAssessment,
} from "../services/api";
import {
  formatWorkflowStatus,
  type AssessmentRecord,
  type ObservationRecord,
  type PatientRecord,
} from "../types/clinical";

export function NewAssessmentPage() {
  const [searchParams] = useSearchParams();
  const initialPatientId = searchParams.get("patientId") ?? "";
  const draftIdParam = searchParams.get("draftId") ?? "";

  const [step, setStep] = useState(1);
  const [patients, setPatients] = useState<PatientRecord[]>([]);
  const [patientSearch, setPatientSearch] = useState("");
  const [searchingPatients, setSearchingPatients] = useState(false);
  const [selectedPatientId, setSelectedPatientId] = useState(initialPatientId);
  const [selectedPatientRecord, setSelectedPatientRecord] = useState<PatientRecord | null>(null);
  const [observations, setObservations] = useState<ObservationRecord[]>([]);
  const [selectedObsIds, setSelectedObsIds] = useState<string[]>([]);
  const [cutoffAt, setCutoffAt] = useState(() =>
    new Date().toISOString().slice(0, 16)
  );
  const [clinicalNotes, setClinicalNotes] = useState("");
  const [draftId, setDraftId] = useState<string>(draftIdParam);
  const [savedAssessment, setSavedAssessment] = useState<AssessmentRecord | null>(null);

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let active = true;
    const loadInit = async () => {
      const pRes = await getPatients({ status: "active", limit: 50 });
      if (!active) return;
      setPatients(pRes.items);
      if (initialPatientId) {
        const match = pRes.items.find((p) => p.id === initialPatientId);
        if (match) setSelectedPatientRecord(match);
      }

      if (draftIdParam) {
        const draft = await getAssessment(draftIdParam);
        if (!active) return;
        setDraftId(draft.id);
        setSelectedPatientId(draft.patient_id);
        setSelectedObsIds(draft.selected_observation_ids);
        setClinicalNotes(draft.clinical_notes ?? "");
        setCutoffAt(new Date(draft.assessment_cutoff_at).toISOString().slice(0, 16));
        setSavedAssessment(draft);
        if (draft.assessment_status === "SUBMITTED_AWAITING_MODEL") {
          setStep(5);
        }
      }
    };

    loadInit()
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to initialize wizard."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [draftIdParam, initialPatientId]);

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      setSearchingPatients(true);
      getPatients({
        status: "active",
        search: patientSearch.trim() || undefined,
        limit: 50,
      })
        .then((res) => {
          if (active) setPatients(res.items);
        })
        .catch(() => {
          // keep prior list on transient failure
        })
        .finally(() => {
          if (active) setSearchingPatients(false);
        });
    }, 180);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [patientSearch]);

  useEffect(() => {
    if (!selectedPatientId) return;
    let active = true;
    getPatientObservations(selectedPatientId)
      .then((res) => {
        if (active) setObservations(res.items);
      })
      .catch(() => {
        if (active) setObservations([]);
      });
    return () => {
      active = false;
    };
  }, [selectedPatientId]);

  const selectedPatient =
    patients.find((p) => p.id === selectedPatientId) ?? selectedPatientRecord;
  const filteredPatients = patients;

  function toggleObservation(obsId: string) {
    setSelectedObsIds((prev) =>
      prev.includes(obsId) ? prev.filter((id) => id !== obsId) : [...prev, obsId]
    );
  }

  async function persistDraft(): Promise<AssessmentRecord> {
    const cutoffIso = new Date(cutoffAt).toISOString();
    if (!draftId) {
      const created = await createAssessment({
        patient_id: selectedPatientId,
        assessment_cutoff_at: cutoffIso,
        clinical_notes: clinicalNotes.trim() || null,
        selected_observation_ids: selectedObsIds,
      });
      setDraftId(created.id);
      setSavedAssessment(created);
      return created;
    }
    const updated = await updateAssessment(draftId, {
      assessment_cutoff_at: cutoffIso,
      clinical_notes: clinicalNotes.trim() || null,
      selected_observation_ids: selectedObsIds,
    });
    setSavedAssessment(updated);
    return updated;
  }

  async function handleSaveDraft() {
    if (!selectedPatientId) {
      setError("Select an active synthetic patient first.");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const saved = await persistDraft();
      setNotice(`Draft assessment saved (${saved.id.slice(0, 8)}).`);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to save draft.");
    } finally {
      setBusy(false);
    }
  }

  async function handleValidateAndReview() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const current = await persistDraft();
      const validated = await validateAssessment(current.id);
      setSavedAssessment(validated);
      setNotice("Assessment inputs validated successfully.");
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Validation failed.");
    } finally {
      setBusy(false);
    }
  }

  function handleClearSelectedPatient() {
    const hasUnsaved = selectedObsIds.length > 0 || clinicalNotes.trim().length > 0 || Boolean(draftId);
    if (hasUnsaved && !window.confirm("Remove the selected patient and clear any unsaved selections?")) {
      return;
    }
    setSelectedPatientId("");
    setSelectedPatientRecord(null);
    setObservations([]);
    setSelectedObsIds([]);
    setClinicalNotes("");
    setDraftId("");
    setSavedAssessment(null);
    setNotice("");
    setError("");
    setStep(1);
  }

  async function handleCancelDraft() {
    if (!draftId) return;
    if (!window.confirm("Cancel this draft assessment? Cancelled drafts remain in history for audit.")) {
      return;
    }
    setBusy(true);
    setError("");
    try {
      const { cancelAssessment } = await import("../services/api");
      await cancelAssessment(draftId);
      setDraftId("");
      setSavedAssessment(null);
      setSelectedObsIds([]);
      setClinicalNotes("");
      setStep(1);
      setNotice("Draft assessment cancelled.");
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Unable to cancel draft.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmit() {
    if (!savedAssessment) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const submitted = await submitAssessment(savedAssessment.id);
      setSavedAssessment(submitted);
      setStep(5);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Submission failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShellLayout title="New CKD Assessment">
      <div className="card" style={{ maxWidth: "880px" }}>
        <div className="card-header">
          <h2 className="card-title">
            Step {step} of 5:{" "}
            {step === 1
              ? "Patient Selection"
              : step === 2
                ? "Clinical Information"
                : step === 3
                  ? "Assessment Details"
                  : step === 4
                    ? "Review & Validation"
                    : "Assessment Saved"}
          </h2>
          <StatusBadge tone="warning">Prediction Disabled</StatusBadge>
        </div>

        <AlertBanner tone="info">
          Structured application assessment record only. No CKD risk prediction or diagnosis is executed.
        </AlertBanner>

        {error && <AlertBanner tone="error">{error}</AlertBanner>}
        {notice && <AlertBanner tone="success">{notice}</AlertBanner>}

        {loading ? (
          <StateNotice loading title="Loading assessment wizard" message="Preparing active synthetic patients..." />
        ) : (
          <>
            {step === 1 && (
              <div>
                <div className="toolbar" style={{ justifyContent: "space-between" }}>
                  <input
                    type="search"
                    className="form-input"
                    style={{ maxWidth: "320px" }}
                    placeholder="Search active synthetic patient..."
                    value={patientSearch}
                    onChange={(e) => setPatientSearch(e.target.value)}
                    aria-label="Search active synthetic patient"
                  />
                  <Link to="/staff/patients/new" className="btn btn-secondary btn-sm">
                    Register New Patient
                  </Link>
                </div>

                  <div className="form-field">
                  <label className="form-label" htmlFor="wizard-patient-select">
                    Select Active Synthetic Patient {searchingPatients ? "(Searching...)" : ""}
                  </label>
                  <select
                    id="wizard-patient-select"
                    className="form-select"
                    value={selectedPatientId}
                    onChange={(e) => {
                      const nextId = e.target.value;
                      setSelectedPatientId(nextId);
                      setSelectedPatientRecord(
                        patients.find((p) => p.id === nextId) ?? null
                      );
                      setSelectedObsIds([]);
                    }}
                  >
                    <option value="">
                      {filteredPatients.length === 0
                        ? "-- No active patients match search --"
                        : "-- Choose synthetic patient --"}
                    </option>
                    {filteredPatients.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.patient_code} — {p.display_name} (Age: {p.synthetic_age_years ?? "?"}, Sex: {p.synthetic_sex ?? "?"})
                      </option>
                    ))}
                  </select>
                </div>

                {selectedPatient && (
                  <div className="alert alert-info" style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px" }}>
                    <div>
                      <strong>Selected:</strong> {selectedPatient.display_name} ({selectedPatient.patient_code}) · Age:{" "}
                      {selectedPatient.synthetic_age_years ?? "Missing"} · Sex:{" "}
                      {selectedPatient.synthetic_sex ?? "Missing"}
                    </div>
                    <div style={{ display: "flex", gap: "8px" }}>
                      <Button type="button" size="sm" variant="secondary" onClick={handleClearSelectedPatient}>
                        Clear / Change Patient
                      </Button>
                      {draftId && (
                        <Button type="button" size="sm" variant="danger" onClick={() => void handleCancelDraft()} disabled={busy}>
                          Cancel Draft
                        </Button>
                      )}
                    </div>
                  </div>
                )}

                <div className="modal-actions">
                  <Button
                    disabled={!selectedPatientId}
                    onClick={() => {
                      setError("");
                      setStep(2);
                    }}
                  >
                    Next: Clinical Information
                  </Button>
                </div>
              </div>
            )}

            {step === 2 && (
              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "12px" }}>
                  <p style={{ margin: 0, fontSize: "0.9rem", color: "var(--color-text-muted)" }}>
                    Select recorded observations for {selectedPatient?.patient_code}:
                  </p>
                  {selectedPatient && (
                    <Link to={`/staff/patients/${selectedPatient.id}`} className="btn btn-secondary btn-sm">
                      Open Patient Profile to Record Observation
                    </Link>
                  )}
                </div>

                {observations.length === 0 ? (
                  <StateNotice
                    title="No observations recorded"
                    message="Record at least one clinical observation on the patient profile before validating."
                  />
                ) : (
                  <div className="table-wrap" style={{ maxHeight: "320px", overflowY: "auto" }}>
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Select</th>
                          <th>Parameter</th>
                          <th>Value</th>
                          <th>Unit</th>
                          <th>Observed At</th>
                        </tr>
                      </thead>
                      <tbody>
                        {observations.map((obs) => (
                          <tr key={obs.id}>
                            <td>
                              <input
                                type="checkbox"
                                checked={selectedObsIds.includes(obs.id)}
                                onChange={() => toggleObservation(obs.id)}
                                aria-label={`Select observation ${obs.observation_type} at ${obs.observed_at}`}
                              />
                            </td>
                            <td><code>{obs.observation_type}</code></td>
                            <td>
                              {obs.is_missing ? (
                                <StatusBadge tone="warning">Not recorded</StatusBadge>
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

                <div className="modal-actions">
                  <Button variant="secondary" onClick={() => setStep(1)}>
                    Back
                  </Button>
                  <Button onClick={() => setStep(3)}>Next: Assessment Details</Button>
                </div>
              </div>
            )}

            {step === 3 && (
              <div>
                <TextField
                  id="assessment-cutoff"
                  label="Assessment Cutoff Date & Time"
                  type="datetime-local"
                  value={cutoffAt}
                  onChange={(e) => setCutoffAt(e.target.value)}
                />

                <div className="form-field">
                  <label className="form-label" htmlFor="assessment-notes">
                    Clinical Context Notes (optional, synthetic)
                  </label>
                  <textarea
                    id="assessment-notes"
                    className="form-textarea"
                    rows={3}
                    value={clinicalNotes}
                    onChange={(e) => setClinicalNotes(e.target.value)}
                    placeholder="Enter synthetic clinical workflow notes..."
                  />
                </div>

                <div className="modal-actions">
                  <Button variant="secondary" onClick={() => setStep(2)}>
                    Back
                  </Button>
                  <Button variant="secondary" onClick={() => void handleSaveDraft()} disabled={busy}>
                    Save Draft
                  </Button>
                  <Button
                    onClick={() => {
                      setError("");
                      setStep(4);
                    }}
                  >
                    Next: Review & Validate
                  </Button>
                </div>
              </div>
            )}

            {step === 4 && (
              <div>
                <div style={{ display: "grid", gap: "10px", marginBottom: "16px", fontSize: "0.92rem" }}>
                  <div>
                    <strong>Patient:</strong> {selectedPatient?.display_name} ({selectedPatient?.patient_code})
                  </div>
                  <div>
                    <strong>Selected Observations:</strong> {selectedObsIds.length}
                  </div>
                  <div>
                    <strong>Assessment Cutoff:</strong> {new Date(cutoffAt).toLocaleString()}
                  </div>
                  <div>
                    <strong>Validation Status:</strong>{" "}
                    <StatusBadge
                      tone={savedAssessment?.assessment_status === "VALIDATED" ? "success" : "warning"}
                    >
                      {savedAssessment ? formatWorkflowStatus(savedAssessment.assessment_status) : "Not yet validated"}
                    </StatusBadge>
                  </div>
                </div>

                <div className="modal-actions">
                  <Button variant="secondary" onClick={() => setStep(3)} disabled={busy}>
                    Back
                  </Button>
                  <Button
                    variant="secondary"
                    onClick={() => void handleValidateAndReview()}
                    disabled={busy}
                  >
                    {busy ? "Validating..." : "Validate Inputs"}
                  </Button>
                  <Button
                    onClick={() => void handleSubmit()}
                    disabled={busy || savedAssessment?.assessment_status !== "VALIDATED"}
                  >
                    {busy ? "Submitting..." : "Save & Submit Assessment"}
                  </Button>
                </div>
              </div>
            )}

            {step === 5 && savedAssessment && (
              <div style={{ textAlign: "center", padding: "12px 0" }}>
                <CheckCircle2 size={42} color="var(--color-accent)" style={{ marginBottom: "8px" }} />
                <h3 style={{ margin: "0 0 8px", color: "var(--color-primary)" }}>
                  Assessment saved successfully.
                </h3>
                <p style={{ margin: "0 0 14px", color: "var(--color-text-muted)" }}>
                  Assessment ID: <code>{savedAssessment.id}</code> · Status:{" "}
                  <StatusBadge tone="success">{formatWorkflowStatus(savedAssessment.assessment_status)}</StatusBadge>
                </p>

                <AlertBanner tone="warning">
                  <strong>Prediction not executed — no approved model is available.</strong>
                  <br />
                  Synthetic development prototype — not for clinical use.
                </AlertBanner>

                <div style={{ display: "flex", gap: "10px", justifyContent: "center", flexWrap: "wrap" }}>
                  <Link to="/staff/assessments" className="btn btn-primary btn-sm">
                    View Assessment History
                  </Link>
                  <Link
                    to={`/staff/patients/${savedAssessment.patient_id}`}
                    className="btn btn-secondary btn-sm"
                  >
                    Return to Patient Profile
                  </Link>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </AppShellLayout>
  );
}
