import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CheckCircle2, RefreshCw } from "lucide-react";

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
  cancelAssessment,
  createAssessment,
  fetchReportPdfBlob,
  generateAssessmentReport,
  getAssessment,
  getPatientAssessmentPreparation,
  getPatients,
  runAssessmentResearchPrediction,
  submitAssessment,
  updateAssessment,
  validateAssessment,
} from "../services/api";
import {
  formatWorkflowStatus,
  type AssessmentPreparationResponse,
  type AssessmentRecord,
  type PatientRecord,
  type PreparedParameterMeasurement,
  type RecordQualityCategory,
  type ResearchPredictionResultResponse,
} from "../types/clinical";

function formatLocalDateTimeInput(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`;
}

function qualityBadgeTone(category: RecordQualityCategory): "success" | "warning" | "danger" {
  if (category === "RECORDS_AVAILABLE") return "success";
  if (category === "RECORDS_REQUIRE_REVIEW") return "warning";
  return "danger";
}

function qualityLabel(category: RecordQualityCategory): string {
  switch (category) {
    case "RECORDS_AVAILABLE":
      return "Records Available";
    case "RECORDS_REQUIRE_REVIEW":
      return "Records Require Review";
    case "NO_CLINICAL_RECORDS":
      return "No Clinical Records";
    case "CLINICAL_INFORMATION_INCOMPLETE":
      return "Clinical Information Incomplete";
  }
}

function formatHistoryValue(val: string): string {
  switch (val) {
    case "YES":
      return "Yes";
    case "NO":
      return "No";
    default:
      return "Unknown";
  }
}

export function NewAssessmentPage() {
  const [searchParams] = useSearchParams();
  const initialPatientId = searchParams.get("patientId") ?? "";
  const draftIdParam = searchParams.get("draftId") ?? "";

  const [patients, setPatients] = useState<PatientRecord[]>([]);
  const [patientSearch, setPatientSearch] = useState("");
  const [searchingPatients, setSearchingPatients] = useState(false);
  const [selectedPatientId, setSelectedPatientId] = useState(initialPatientId);
  const [preparation, setPreparation] = useState<AssessmentPreparationResponse | null>(null);
  const [loadingPrep, setLoadingPrep] = useState(false);

  const [cutoffAt, setCutoffAt] = useState(() => formatLocalDateTimeInput(new Date()));
  const [clinicalNotes, setClinicalNotes] = useState("");
  const [draftId, setDraftId] = useState<string>(draftIdParam);
  const [savedAssessment, setSavedAssessment] = useState<AssessmentRecord | null>(null);
  const [completed, setCompleted] = useState(false);
  const [researchResult, setResearchResult] =
    useState<ResearchPredictionResultResponse | null>(null);
  const [researchMissingNotice, setResearchMissingNotice] = useState("");
  const [pdfBusy, setPdfBusy] = useState(false);

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const prepAbortRef = useRef<AbortController | null>(null);
  const prepSeqRef = useRef(0);

  const fetchPreparation = useCallback(async (patientId: string, cutoffLocal: string) => {
    if (!patientId) {
      prepAbortRef.current?.abort();
      setPreparation(null);
      return;
    }

    prepAbortRef.current?.abort();
    const controller = new AbortController();
    prepAbortRef.current = controller;
    const seq = ++prepSeqRef.current;

    setLoadingPrep(true);
    setError("");
    try {
      const isoCutoff = new Date(cutoffLocal).toISOString();
      const data = await getPatientAssessmentPreparation(patientId, isoCutoff, controller.signal);
      if (seq !== prepSeqRef.current || controller.signal.aborted) return;
      setPreparation(data);
    } catch (err) {
      if ((err as Error)?.name === "AbortError" || controller.signal.aborted) return;
      if (seq === prepSeqRef.current) {
        setPreparation(null);
        setError(
          err instanceof ApiClientError
            ? err.message
            : "Failed to retrieve patient clinical records."
        );
      }
    } finally {
      if (seq === prepSeqRef.current) {
        setLoadingPrep(false);
      }
    }
  }, []);

  useEffect(() => {
    let active = true;
    const loadInit = async () => {
      const pRes = await getPatients({ status: "active", limit: 100 });
      if (!active) return;
      setPatients(pRes.items);

      if (draftIdParam) {
        const draft = await getAssessment(draftIdParam);
        if (!active) return;
        setDraftId(draft.id);
        setSelectedPatientId(draft.patient_id);
        setClinicalNotes(draft.clinical_notes ?? "");
        const localCutoff = formatLocalDateTimeInput(new Date(draft.assessment_cutoff_at));
        setCutoffAt(localCutoff);
        setSavedAssessment(draft);
        if (draft.assessment_status === "SUBMITTED_AWAITING_MODEL") {
          setCompleted(true);
        }
      }
    };

    loadInit()
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to initialize assessment workflow."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      prepAbortRef.current?.abort();
    };
  }, [draftIdParam]);

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      setSearchingPatients(true);
      getPatients({
        status: "active",
        search: patientSearch.trim() || undefined,
        limit: 100,
      })
        .then((res) => {
          if (active) setPatients(res.items);
        })
        .catch(() => {
          // Keep existing patient options if search fails temporarily.
        })
        .finally(() => {
          if (active) setSearchingPatients(false);
        });
    }, 250);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [patientSearch]);

  useEffect(() => {
    if (!selectedPatientId || completed) return;
    const timer = window.setTimeout(() => {
      void fetchPreparation(selectedPatientId, cutoffAt);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [selectedPatientId, cutoffAt, completed, fetchPreparation]);

  const groupedMeasurements = useMemo(() => {
    const groups = new Map<string, PreparedParameterMeasurement[]>();
    for (const item of preparation?.latest_measurements ?? []) {
      const list = groups.get(item.category) ?? [];
      list.push(item);
      groups.set(item.category, list);
    }
    return Array.from(groups.entries());
  }, [preparation]);

  const hasPreparedObservations = (preparation?.prepared_observation_ids.length ?? 0) > 0;
  const isArchivedPatient = Boolean(preparation?.is_archived_patient);

  const ensureDraftSaved = async (): Promise<AssessmentRecord> => {
    if (!preparation) {
      throw new Error("Select a patient first.");
    }
    const payloadBase = {
      assessment_cutoff_at: new Date(cutoffAt).toISOString(),
      clinical_notes: clinicalNotes.trim() || undefined,
      selected_observation_ids: preparation.prepared_observation_ids,
      expected_source_digest: preparation.source_digest,
    };

    const current = draftId
      ? await updateAssessment(draftId, payloadBase)
      : await createAssessment({
          patient_id: preparation.patient.id,
          ...payloadBase,
        });
    setDraftId(current.id);
    setSavedAssessment(current);
    return current;
  };

  const handleSaveDraft = async () => {
    if (!preparation) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const draft = await ensureDraftSaved();
      setNotice(`Draft assessment ${draft.id.slice(0, 8)} saved with retrieved clinical records.`);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to save draft.");
    } finally {
      setBusy(false);
    }
  };

  const handleValidate = async () => {
    if (!preparation) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const draft = await ensureDraftSaved();
      const validated = await validateAssessment(draft.id);
      setSavedAssessment(validated);
      setNotice("Patient clinical record snapshot validated and locked for submission.");
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Validation failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = async () => {
    if (!preparation) return;
    setBusy(true);
    setError("");
    setNotice("");
    setResearchResult(null);
    setResearchMissingNotice("");
    try {
      let current = savedAssessment;
      if (!current || current.assessment_status !== "VALIDATED") {
        const draft = await ensureDraftSaved();
        current = await validateAssessment(draft.id);
      }
      const submitted = await submitAssessment(current.id);
      setSavedAssessment(submitted);

      if (preparation.research_eligible) {
        try {
          const pred = await runAssessmentResearchPrediction(submitted.id);
          setResearchResult(pred);
          setNotice("Assessment submitted and synthetic research prediction generated.");
        } catch (predErr) {
          setResearchMissingNotice(
            predErr instanceof ApiClientError
              ? predErr.message
              : "Research prediction could not be executed automatically."
          );
          setNotice("Assessment submitted and persisted.");
        }
      } else {
        if ((preparation.research_missing_inputs ?? []).length > 0) {
          setResearchMissingNotice(
            `Missing inputs for published research model: ${(
              preparation.research_missing_inputs ?? []
            ).join(", ")}.`
          );
        }
        setNotice("Assessment submitted and persisted.");
      }

      setCompleted(true);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to submit assessment.");
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadPdf = async () => {
    if (!savedAssessment) return;
    setPdfBusy(true);
    setError("");
    try {
      const report = await generateAssessmentReport(savedAssessment.id);
      const { blob, filename } = await fetchReportPdfBlob(report.id, "download");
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
        err instanceof ApiClientError ? err.message : "Failed to generate PDF report."
      );
    } finally {
      setPdfBusy(false);
    }
  };

  const handleCancelDraft = async () => {
    if (!draftId) return;
    setBusy(true);
    setError("");
    try {
      await cancelAssessment(draftId);
      setDraftId("");
      setSavedAssessment(null);
      setNotice("Draft assessment cancelled.");
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to cancel draft.");
    } finally {
      setBusy(false);
    }
  };

  const handleClearPatient = () => {
    prepAbortRef.current?.abort();
    setSelectedPatientId("");
    setPreparation(null);
    setDraftId("");
    setSavedAssessment(null);
    setCompleted(false);
    setError("");
    setNotice("");
  };

  return (
    <AppShellLayout title="New CKD Assessment">
      <div className="stack">
        {error && <AlertBanner tone="error">{error}</AlertBanner>}
        {notice && <AlertBanner tone="success">{notice}</AlertBanner>}

        {loading ? (
          <div className="panel">
            <StateNotice title="Loading assessment workspace..." message="Preparing patient directory." />
          </div>
        ) : completed && savedAssessment ? (
          <div className="panel" style={{ textAlign: "center", padding: "28px" }}>
            <CheckCircle2 size={44} color="var(--color-accent)" style={{ marginBottom: "10px" }} />
            {researchResult ? (
              <>
                <h2 style={{ margin: "0 0 8px", color: "var(--color-primary)" }}>
                  Assessment Completed — Research Prediction Generated
                </h2>
                <p style={{ margin: "0 0 14px", color: "var(--color-text-muted)" }}>
                  Assessment ID: <code>{savedAssessment.id}</code> · Patient:{" "}
                  <strong>{researchResult.patient_code}</strong> · Classification:{" "}
                  <StatusBadge tone="info">SYNTHETIC_RESEARCH_ONLY</StatusBadge>
                </p>

                <AlertBanner tone="warning">
                  <strong>
                    SYNTHETIC RESEARCH ONLY · NOT CLINICALLY VALIDATED · NOT JUDGE-APPROVED · NOT INTENDED FOR DIAGNOSIS OR TREATMENT
                  </strong>
                  <br />
                  Approved Clinical Model: Unavailable (PREDICTION_ENABLED=false).
                </AlertBanner>

                <div
                  className="stats-grid"
                  style={{ marginTop: "16px", marginBottom: "16px", textAlign: "left" }}
                >
                  <div className="card stat-card">
                    <div>
                      <div className="stat-label">Gradient Boosting Probability</div>
                      <div className="stat-value">
                        {(researchResult.gradient_boosting_probability * 100).toFixed(2)}%
                      </div>
                      <div className="muted-text" style={{ fontSize: "0.82rem" }}>
                        Class: {researchResult.gradient_boosting_class}
                      </div>
                    </div>
                  </div>
                  <div className="card stat-card">
                    <div>
                      <div className="stat-label">Logistic Regression Probability</div>
                      <div className="stat-value">
                        {(researchResult.logistic_regression_probability * 100).toFixed(2)}%
                      </div>
                      <div className="muted-text" style={{ fontSize: "0.82rem" }}>
                        Class: {researchResult.logistic_regression_class}
                      </div>
                    </div>
                  </div>
                </div>

                <div
                  style={{
                    textAlign: "left",
                    fontSize: "0.86rem",
                    color: "var(--color-text-muted)",
                    border: "1px solid var(--color-border)",
                    borderRadius: "8px",
                    padding: "12px 14px",
                    marginBottom: "16px",
                  }}
                >
                  <div>
                    <strong>Model Identity:</strong> {researchResult.model_bundle_identity} (
                    {researchResult.model_family})
                  </div>
                  <div>
                    <strong>Prediction Target &amp; Horizon:</strong>{" "}
                    <code>{researchResult.target}</code> ({researchResult.horizon_months}-month horizon)
                  </div>
                  <div>
                    <strong>Assessment Reference Date:</strong>{" "}
                    {new Date(researchResult.assessment_cutoff_at).toLocaleString()} ·{" "}
                    <strong>Prediction Timestamp:</strong>{" "}
                    {new Date(researchResult.predicted_at_utc).toLocaleString()}
                  </div>
                </div>

                <div
                  style={{
                    display: "flex",
                    gap: "10px",
                    justifyContent: "center",
                    flexWrap: "wrap",
                    marginTop: "16px",
                  }}
                >
                  <Link
                    to={`/staff/assessments/${savedAssessment.id}`}
                    className="btn btn-primary btn-sm"
                  >
                    View Full Results
                  </Link>
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    onClick={() => void handleDownloadPdf()}
                    disabled={pdfBusy}
                  >
                    {pdfBusy ? "Generating PDF..." : "Download PDF Report"}
                  </Button>
                  <Link to="/staff/assessments" className="btn btn-secondary btn-sm">
                    Assessment History
                  </Link>
                  <Link
                    to={`/staff/patients/${savedAssessment.patient_id}`}
                    className="btn btn-secondary btn-sm"
                  >
                    Return to Patient Profile
                  </Link>
                </div>
              </>
            ) : (
              <>
                <h2 style={{ margin: "0 0 8px", color: "var(--color-primary)" }}>
                  Assessment Saved
                </h2>
                <p style={{ margin: "0 0 16px", color: "var(--color-text-muted)" }}>
                  Patient: <strong>{preparation?.patient.display_name}</strong> (
                  {preparation?.patient.patient_code}) · Status:{" "}
                  <StatusBadge tone="warning">
                    Saved — Additional Information Required
                  </StatusBadge>
                </p>

                <AlertBanner tone="warning">
                  <strong>
                    Additional measurements are required before a prediction can be generated.
                  </strong>
                  <br />
                  {researchMissingNotice
                    ? researchMissingNotice
                    : "The patient record snapshot has been securely recorded. Synthetic data — not for clinical use."}
                </AlertBanner>

                <div
                  style={{
                    display: "flex",
                    gap: "10px",
                    justifyContent: "center",
                    flexWrap: "wrap",
                    marginTop: "16px",
                  }}
                >
                  <Link
                    to={`/staff/assessments/${savedAssessment.id}`}
                    className="btn btn-primary btn-sm"
                  >
                    View Assessment Details
                  </Link>
                  <Link to="/staff/assessments" className="btn btn-secondary btn-sm">
                    Assessment History
                  </Link>
                  <Link
                    to={`/staff/patients/${savedAssessment.patient_id}`}
                    className="btn btn-secondary btn-sm"
                  >
                    Return to Patient Profile
                  </Link>
                </div>
              </>
            )}
          </div>
        ) : (
          <>
            <div className="panel" style={{ padding: "14px 18px" }}>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                  gap: "10px",
                  fontSize: "0.86rem",
                  fontWeight: 600,
                }}
              >
                <div style={{ color: "var(--color-primary)" }}>Step 1 — Select Patient</div>
                <div style={{ color: preparation ? "var(--color-primary)" : "var(--color-text-muted)" }}>
                  Step 2 — Review Patient Information
                </div>
                <div style={{ color: preparation ? "var(--color-primary)" : "var(--color-text-muted)" }}>
                  Step 3 — Review Assessment Readiness
                </div>
                <div style={{ color: completed ? "var(--color-primary)" : "var(--color-text-muted)" }}>
                  Step 4 — Generate Result
                </div>
              </div>
            </div>

            {/* Section A: Patient Selection */}
            <div className="panel">
              <div className="panel-header">
                <div>
                  <h2 className="panel-title">Step 1 — Select Patient</h2>
                  <p className="panel-subtitle">
                    Search and select an active patient. Clinical information and latest observations are retrieved automatically from the patient record.
                  </p>
                </div>
                {selectedPatientId && (
                  <Button type="button" size="sm" variant="secondary" onClick={handleClearPatient}>
                    Clear / Change Patient
                  </Button>
                )}
              </div>

              <div className="form-grid">
                <TextField
                  id="wizard-patient-search"
                  label="Search Patient by ID or Name"
                  placeholder="Type patient code or display name..."
                  value={patientSearch}
                  onChange={(e) => setPatientSearch(e.target.value)}
                />

                <div className="form-field">
                  <label className="form-label" htmlFor="wizard-patient-select">
                    Active Patient <span aria-hidden="true" style={{ color: "#b91c1c" }}>*</span>{" "}
                    {searchingPatients ? "(Searching...)" : ""}
                  </label>
                  <select
                    id="wizard-patient-select"
                    className="form-select"
                    value={selectedPatientId}
                    onChange={(e) => {
                      const nextId = e.target.value;
                      setSelectedPatientId(nextId);
                      setDraftId("");
                      setSavedAssessment(null);
                      setError("");
                      setNotice("");
                    }}
                  >
                    <option value="">
                      {patients.length === 0 ? "-- No active patients match search --" : "-- Select patient --"}
                    </option>
                    {patients.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.patient_code} — {p.display_name} (Age: {p.synthetic_age_years ?? "?"}, Sex: {p.synthetic_sex ?? "?"})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {preparation && (
                <div className="alert alert-info" style={{ marginTop: "12px", justifyContent: "space-between", flexWrap: "wrap", gap: "8px" }}>
                  <div>
                    <strong>{preparation.patient.display_name}</strong> ({preparation.patient.patient_code}) · Age:{" "}
                    {preparation.patient.synthetic_age_years ?? "Not documented"} · Sex:{" "}
                    {preparation.patient.synthetic_sex ?? "Not documented"} · Registration:{" "}
                    <StatusBadge tone={preparation.patient.registration_status === "COMPLETE" ? "success" : "warning"}>
                      {preparation.patient.registration_status === "COMPLETE" ? "Complete" : "Incomplete"}
                    </StatusBadge>
                  </div>
                  <Link to={`/staff/patients/${preparation.patient.id}`} className="btn btn-secondary btn-sm">
                    Open Patient Profile
                  </Link>
                </div>
              )}
            </div>

            {selectedPatientId && loadingPrep && !preparation && (
              <div className="panel">
                <StateNotice
                  title="Retrieving patient clinical records..."
                  message="Loading patient details, medical history, and latest clinical measurements."
                />
              </div>
            )}

            {preparation && (
              <>
                {/* Section B: Cutoff & Notes */}
                <div className="panel">
                  <div className="panel-header">
                    <div>
                      <h2 className="panel-title">2. Assessment Cutoff & Context</h2>
                      <p className="panel-subtitle">
                        Only clinical observations recorded on or before the cutoff timestamp are included.
                      </p>
                    </div>
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      onClick={() => void fetchPreparation(selectedPatientId, cutoffAt)}
                      disabled={loadingPrep}
                    >
                      <RefreshCw size={14} /> Refresh Records
                    </Button>
                  </div>

                  <div className="form-grid">
                    <TextField
                      id="assessment-cutoff"
                      label="Assessment Cutoff Date & Time *"
                      type="datetime-local"
                      value={cutoffAt}
                      onChange={(e) => {
                        setCutoffAt(e.target.value);
                        setSavedAssessment(null);
                      }}
                    />

                    <div className="form-field">
                      <label className="form-label" htmlFor="assessment-notes">
                        Clinical Context Notes (optional)
                      </label>
                      <textarea
                        id="assessment-notes"
                        className="form-textarea"
                        rows={2}
                        value={clinicalNotes}
                        onChange={(e) => setClinicalNotes(e.target.value)}
                        placeholder="Enter optional clinical context notes..."
                      />
                    </div>
                  </div>
                </div>

                {/* Section C: Record Quality & Historical Availability */}
                <div className="grid-two-col">
                  <div className="panel">
                    <div className="panel-header">
                      <div>
                        <h2 className="panel-title">3. Clinical Record Quality</h2>
                        <p className="panel-subtitle">{preparation.record_quality.summary_message}</p>
                      </div>
                      <StatusBadge tone={qualityBadgeTone(preparation.record_quality.category)}>
                        {qualityLabel(preparation.record_quality.category)}
                      </StatusBadge>
                    </div>

                    {preparation.record_quality.issues.length > 0 ? (
                      <div className="stack" style={{ gap: "8px", marginBottom: "12px" }}>
                        {preparation.record_quality.issues.map((issue, idx) => (
                          <AlertBanner key={`${issue.code}-${idx}`} tone={issue.severity === "warning" ? "warning" : "info"}>
                            {issue.message}
                          </AlertBanner>
                        ))}
                      </div>
                    ) : (
                      <AlertBanner tone="success">
                        All core baseline parameters are present and within expected ranges.
                      </AlertBanner>
                    )}

                    <div style={{ fontSize: "0.84rem", color: "var(--color-text-muted)", marginTop: "10px" }}>
                      {preparation.record_quality.model_eligibility_notice}
                    </div>
                  </div>

                  <div className="panel">
                    <div className="panel-header">
                      <div>
                        <h2 className="panel-title">4. Historical Availability Summary</h2>
                        <p className="panel-subtitle">Factual observation counts up to the selected cutoff</p>
                      </div>
                      <StatusBadge tone={preparation.historical_summary.has_longitudinal_records ? "success" : "info"}>
                        {preparation.historical_summary.has_longitudinal_records
                          ? "Repeated Records Available"
                          : "Single-Point Only"}
                      </StatusBadge>
                    </div>

                    <div className="stack" style={{ gap: "8px", fontSize: "0.9rem" }}>
                      <div>
                        <strong>Observations as of cutoff:</strong>{" "}
                        {preparation.historical_summary.total_observations_as_of_cutoff}
                      </div>
                      <div>
                        <strong>Excluded future observations:</strong>{" "}
                        {preparation.historical_summary.excluded_future_observations}
                      </div>
                      <div>
                        <strong>Parameters with records:</strong>{" "}
                        {preparation.historical_summary.parameters_with_records}
                      </div>
                      <div>
                        <strong>Parameters with repeated measurements:</strong>{" "}
                        {preparation.historical_summary.parameters_with_repeated_measurements}
                      </div>
                      <div>
                        <strong>Earliest observation:</strong>{" "}
                        {preparation.historical_summary.earliest_observed_at
                          ? new Date(preparation.historical_summary.earliest_observed_at).toLocaleString()
                          : "None"}
                      </div>
                      <div>
                        <strong>Latest observation:</strong>{" "}
                        {preparation.historical_summary.latest_observed_at
                          ? new Date(preparation.historical_summary.latest_observed_at).toLocaleString()
                          : "None"}
                      </div>
                    </div>
                  </div>
                </div>

                {/* Section D: Medical History */}
                <div className="panel">
                  <div className="panel-header">
                    <h2 className="panel-title">5. Patient Medical History</h2>
                  </div>
                  <div className="form-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))" }}>
                    <div><strong>Diabetes:</strong> {formatHistoryValue(preparation.medical_history.diabetes_status)}</div>
                    <div><strong>Hypertension:</strong> {formatHistoryValue(preparation.medical_history.hypertension_status)}</div>
                    <div><strong>Smoking:</strong> {formatHistoryValue(preparation.medical_history.smoking_status)}</div>
                    <div><strong>CVD History:</strong> {formatHistoryValue(preparation.medical_history.cvd_history_status)}</div>
                    <div><strong>Prior CKD:</strong> {formatHistoryValue(preparation.medical_history.ckd_history_status)}</div>
                    <div><strong>Prior AKI:</strong> {formatHistoryValue(preparation.medical_history.prior_aki_status)}</div>
                    <div><strong>Family Kidney History:</strong> {formatHistoryValue(preparation.medical_history.family_history_kidney_disease)}</div>
                  </div>
                </div>

                {/* Section E: Automatically Retrieved Latest Measurements */}
                <div className="panel">
                  <div className="panel-header">
                    <div>
                      <h2 className="panel-title">6. Retrieved Latest Clinical Measurements</h2>
                      <p className="panel-subtitle">
                        Automatically selected latest measurement per parameter on or before the cutoff ({preparation.prepared_observation_ids.length} observations included).
                      </p>
                    </div>
                    <Link to={`/staff/patients/${preparation.patient.id}`} className="btn btn-secondary btn-sm">
                      Update Observations on Patient Profile
                    </Link>
                  </div>

                  <div className="stack" style={{ gap: "18px" }}>
                    {groupedMeasurements.map(([categoryName, items]) => (
                      <div key={categoryName}>
                        <h3 style={{ margin: "0 0 8px", fontSize: "0.95rem", color: "var(--color-primary)" }}>
                          {categoryName}
                        </h3>
                        <div className="table-wrap">
                          <table className="data-table">
                            <thead>
                              <tr>
                                <th>Parameter</th>
                                <th>Latest Value</th>
                                <th>Observed At</th>
                                <th>History Count</th>
                                <th>Status</th>
                              </tr>
                            </thead>
                            <tbody>
                              {items.map((item) => (
                                <tr key={item.observation_type}>
                                  <td>
                                    <strong>{item.label}</strong>
                                    {item.is_required_for_registration && (
                                      <span style={{ marginLeft: "6px", fontSize: "0.75rem", color: "var(--color-text-muted)" }}>
                                        (Core)
                                      </span>
                                    )}
                                  </td>
                                  <td>
                                    {item.observation_id === null || item.is_missing ? (
                                      <span style={{ color: "var(--color-text-muted)" }}>Not recorded</span>
                                    ) : (
                                      <>
                                        <strong>
                                          {item.numeric_value} {item.canonical_unit}
                                        </strong>
                                        {item.original_unit &&
                                          item.original_unit !== item.canonical_unit &&
                                          item.original_value !== null && (
                                            <span style={{ marginLeft: "6px", fontSize: "0.78rem", color: "var(--color-text-muted)" }}>
                                              (Entered: {item.original_value} {item.original_unit})
                                            </span>
                                          )}
                                      </>
                                    )}
                                  </td>
                                  <td>
                                    {item.observed_at
                                      ? new Date(item.observed_at).toLocaleString()
                                      : "—"}
                                  </td>
                                  <td>{item.record_count_as_of_cutoff}</td>
                                  <td>
                                    {item.has_same_timestamp_conflict ? (
                                      <StatusBadge tone="warning">Timestamp Conflict</StatusBadge>
                                    ) : item.out_of_range ? (
                                      <StatusBadge tone="warning">Out of Range</StatusBadge>
                                    ) : item.observation_id && !item.is_missing ? (
                                      <StatusBadge tone="success">Ready</StatusBadge>
                                    ) : (
                                      <StatusBadge tone="info">Missing</StatusBadge>
                                    )}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Section F: Review & Actions */}
                <div className="panel">
                  <div className="panel-header">
                    <div>
                      <h2 className="panel-title">Step 4 — Generate Result</h2>
                      <p className="panel-subtitle">
                        Review readiness and generate the synthetic research assessment result, or save the clinical snapshot if additional measurements are still pending.
                      </p>
                    </div>
                    <StatusBadge
                      tone={savedAssessment?.assessment_status === "VALIDATED" ? "success" : "warning"}
                    >
                      {savedAssessment
                        ? formatWorkflowStatus(savedAssessment.assessment_status)
                        : "Not Yet Validated"}
                    </StatusBadge>
                  </div>

                  <div style={{ marginBottom: "14px" }}>
                    {preparation.research_eligible ? (
                      <AlertBanner tone="info">
                        <strong>Ready to Generate Result:</strong> All required patient details and clinical measurements are available.
                      </AlertBanner>
                    ) : (
                      <AlertBanner tone="warning">
                        <strong>Additional measurements are required before a prediction can be generated.</strong>
                        {(preparation.research_missing_inputs ?? []).length > 0 && (
                          <div style={{ marginTop: "6px" }}>
                            Missing: {(preparation.research_missing_inputs ?? []).join(", ")}.
                          </div>
                        )}
                        <div style={{ marginTop: "6px" }}>
                          <Link to={`/staff/patients/${preparation.patient.id}`}>
                            Record Clinical Observations
                          </Link>
                        </div>
                      </AlertBanner>
                    )}
                  </div>

                  <div className="modal-actions" style={{ justifyContent: "flex-start", flexWrap: "wrap" }}>
                    {draftId && (
                      <Button
                        type="button"
                        variant="danger"
                        onClick={() => void handleCancelDraft()}
                        disabled={busy}
                      >
                        Cancel Draft
                      </Button>
                    )}
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => void handleSaveDraft()}
                      disabled={busy || isArchivedPatient}
                    >
                      Save Draft
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => void handleValidate()}
                      disabled={busy || !hasPreparedObservations || isArchivedPatient}
                    >
                      {busy ? "Validating..." : "Validate Inputs"}
                    </Button>
                    {preparation.research_eligible ? (
                      <Button
                        type="button"
                        onClick={() => void handleSubmit()}
                        disabled={busy || !hasPreparedObservations || isArchivedPatient}
                      >
                        {busy ? "Generating Result..." : "Generate Assessment Result"}
                      </Button>
                    ) : (
                      <Button
                        type="button"
                        variant="secondary"
                        onClick={() => void handleSubmit()}
                        disabled={busy || !hasPreparedObservations || isArchivedPatient}
                      >
                        {busy ? "Saving..." : "Save Without Prediction"}
                      </Button>
                    )}
                  </div>
                </div>
              </>
            )}
          </>
        )}
      </div>
    </AppShellLayout>
  );
}
