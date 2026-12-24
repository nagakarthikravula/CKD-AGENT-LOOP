import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { ClinicalMeasurementForm } from "../components/ClinicalMeasurementForm";
import { AlertBanner, Button, StateNotice, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  ApiClientError,
  completePatientRegistration,
  createPatient,
  getObservationCatalog,
  getPatient,
  getPatientObservations,
} from "../services/api";
import type {
  HistoryResponse,
  ObservationCatalogItem,
  SyntheticSex,
} from "../types/clinical";
import { localInputToUtcIso, toLocalDateTimeInputValue } from "../utils/datetime";
import { validateObservationInput } from "../utils/observationValidation";
import { validatePatientAge, validatePatientName } from "../utils/patientValidation";

const REQUIRED_BASELINE_TYPES = ["serum_creatinine", "systolic_bp", "diastolic_bp"];

export function RegisterPatientPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const resumePatientId = searchParams.get("resume");

  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [catalog, setCatalog] = useState<ObservationCatalogItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  // Step 1: Patient Details
  const [displayName, setDisplayName] = useState("");
  const [age, setAge] = useState("");
  const [sex, setSex] = useState<SyntheticSex>("UNKNOWN");
  const [diabetesHistory, setDiabetesHistory] = useState<HistoryResponse>("UNKNOWN");
  const [hypertensionHistory, setHypertensionHistory] = useState<HistoryResponse>("UNKNOWN");
  const [existingObsTypes, setExistingObsTypes] = useState<string[]>([]);
  const [existingPatientCode, setExistingPatientCode] = useState<string | null>(null);

  // Step 2: Clinical Measurements
  const [observedAt, setObservedAt] = useState(() => toLocalDateTimeInputValue());
  const [values, setValues] = useState<Record<string, string>>({});
  const [units, setUnits] = useState<Record<string, string>>({});

  useEffect(() => {
    let active = true;
    async function init() {
      try {
        const cat = await getObservationCatalog();
        if (!active) return;
        setCatalog(cat);
        const defaultUnits: Record<string, string> = {};
        for (const item of cat) {
          defaultUnits[item.observation_type] = item.canonical_unit ?? item.unit;
        }
        setUnits(defaultUnits);

        if (resumePatientId) {
          const [pat, obsRes] = await Promise.all([
            getPatient(resumePatientId),
            getPatientObservations(resumePatientId),
          ]);
          if (!active) return;
          setExistingPatientCode(pat.patient_code);
          setDisplayName(pat.display_name);
          setAge(pat.synthetic_age_years !== null ? String(pat.synthetic_age_years) : "");
          setSex(pat.synthetic_sex ?? "UNKNOWN");
          setDiabetesHistory(pat.diabetes_history ?? "UNKNOWN");
          setHypertensionHistory(pat.hypertension_history ?? "UNKNOWN");
          setExistingObsTypes(
            obsRes.items
              .filter((o) => !o.is_missing && o.numeric_value !== null)
              .map((o) => o.observation_type)
          );
        }
      } catch (err) {
        if (active) {
          setError(err instanceof ApiClientError ? err.message : "Unable to load registration form.");
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    void init();
    return () => {
      active = false;
    };
  }, [resumePatientId]);

  const enteredObservations = useMemo(() => {
    const out: Array<{
      observation_type: string;
      label: string;
      numeric_value: number;
      unit: string;
    }> = [];
    for (const item of catalog) {
      const raw = (values[item.observation_type] ?? "").trim();
      if (!raw) continue;
      const num = Number(raw);
      if (Number.isFinite(num)) {
        out.push({
          observation_type: item.observation_type,
          label: item.label,
          numeric_value: num,
          unit: units[item.observation_type] || item.canonical_unit || item.unit,
        });
      }
    }
    return out;
  }, [catalog, values, units]);

  const missingRequiredTypes = useMemo(() => {
    const enteredSet = new Set([
      ...existingObsTypes,
      ...enteredObservations.map((o) => o.observation_type),
    ]);
    return REQUIRED_BASELINE_TYPES.filter((t) => !enteredSet.has(t));
  }, [enteredObservations, existingObsTypes]);

  function validateStep1(): boolean {
    const errs: Record<string, string> = {};
    const nameErr = validatePatientName(displayName);
    if (nameErr) errs.displayName = nameErr;
    const ageErr = validatePatientAge(age);
    if (ageErr) errs.age = ageErr;
    setFieldErrors(errs);
    if (Object.keys(errs).length > 0) {
      setError("Please correct the highlighted patient details before continuing.");
      const firstId = errs.displayName ? "wiz-name" : "wiz-age";
      document.getElementById(firstId)?.focus();
      return false;
    }
    return true;
  }

  function validateStep2(): boolean {
    const errs: Record<string, string> = {};
    let firstInvalidId: string | null = null;
    for (const item of catalog) {
      const raw = values[item.observation_type] ?? "";
      const chosenUnit = units[item.observation_type] || item.canonical_unit || item.unit;
      const msg = validateObservationInput(item, raw, chosenUnit);
      if (msg) {
        errs[item.observation_type] = msg;
        if (!firstInvalidId) firstInvalidId = `wiz-obs-${item.observation_type}`;
      }
    }
    if (enteredObservations.length > 0 && !observedAt) {
      errs.observedAt = "Select the date and time when measurements were taken.";
      if (!firstInvalidId) firstInvalidId = "wiz-observed-at";
    }
    setFieldErrors(errs);
    if (Object.keys(errs).length > 0) {
      const firstMsg = Object.values(errs)[0];
      setError(`Cannot continue: ${firstMsg} Review the highlighted fields below.`);
      if (firstInvalidId) {
        const el = document.getElementById(firstInvalidId);
        el?.focus();
        el?.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      return false;
    }
    setError("");
    return true;
  }

  async function handleSubmit(mode: "COMPLETE" | "INCOMPLETE") {
    if (!validateStep1() || !validateStep2()) {
      setError("Please review the highlighted fields before saving.");
      return;
    }
    if (mode === "COMPLETE" && missingRequiredTypes.length > 0) {
      setError(
        `Complete registration requires Serum Creatinine, Systolic Blood Pressure, and Diastolic Blood Pressure.`
      );
      return;
    }

    setSubmitting(true);
    setError("");
    try {
      const obsPayload = enteredObservations.map((o) => ({
        observation_type: o.observation_type,
        numeric_value: o.numeric_value,
        is_missing: false,
        unit: o.unit,
      }));
      const isoObservedAt = obsPayload.length > 0 || mode === "COMPLETE"
        ? localInputToUtcIso(observedAt)
        : undefined;

      if (resumePatientId) {
        const updated = await completePatientRegistration(resumePatientId, {
          display_name: displayName.trim(),
          synthetic_age_years: Number(age),
          synthetic_sex: sex,
          diabetes_history: diabetesHistory,
          hypertension_history: hypertensionHistory,
          observed_at: isoObservedAt,
          observations: obsPayload,
        });
        navigate(`/staff/patients/${updated.id}`, {
          state: { flash: "Patient registered successfully." },
        });
      } else {
        const created = await createPatient({
          display_name: displayName.trim(),
          synthetic_age_years: Number(age),
          synthetic_sex: sex,
          diabetes_history: diabetesHistory,
          hypertension_history: hypertensionHistory,
          registration_mode: mode,
          observed_at: isoObservedAt,
          observations: obsPayload,
        });
        navigate(`/staff/patients/${created.id}`, {
          state: {
            flash:
              mode === "COMPLETE"
                ? `Patient registered successfully (${created.patient_code}).`
                : `Incomplete registration saved (${created.patient_code}). You can complete missing measurements later.`,
          },
        });
      }
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to complete this action. Please try again."
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AppShellLayout title={resumePatientId ? "Complete Patient Registration" : "Register New Patient"}>
      <div className="card" style={{ maxWidth: "1080px" }}>
        <div className="card-header" style={{ flexWrap: "wrap", gap: "12px" }}>
          <div>
            <h3 className="card-title">
              {resumePatientId && existingPatientCode
                ? `Resume Registration (${existingPatientCode})`
                : "New Patient Registration"}
            </h3>
            <p className="muted-text" style={{ margin: "4px 0 0" }}>
              Create a patient profile to maintain clinical records, monitor kidney health and manage follow-up assessments.
            </p>
          </div>
          <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
            <StatusBadge tone={step === 1 ? "success" : "info"}>1. Patient Details</StatusBadge>
            <StatusBadge tone={step === 2 ? "success" : "info"}>2. Clinical Information</StatusBadge>
            <StatusBadge tone={step === 3 ? "success" : "info"}>3. Review &amp; Register</StatusBadge>
          </div>
        </div>

        <p className="muted-text" style={{ marginTop: 0, fontSize: "0.86rem" }}>
          Patient identifier assigned automatically.
        </p>

        {error && <AlertBanner tone="error">{error}</AlertBanner>}

        {loading ? (
          <StateNotice loading title="Loading registration form" message="Preparing patient registration..." />
        ) : (
          <>
            {step === 1 && (
              <div>
                <h4 style={{ marginTop: 0, marginBottom: "6px" }}>Step 1: Patient Details</h4>
                <p className="muted-text" style={{ marginTop: 0, marginBottom: "14px", fontSize: "0.88rem" }}>
                  Fields marked with * are required.
                </p>
                <div className="form-grid-equal">
                  <div className="form-field">
                    <label htmlFor="wiz-name" className="form-label">
                      Patient Name <span aria-hidden="true" style={{ color: "#b91c1c" }}>*</span>
                    </label>
                    <input
                      id="wiz-name"
                      className="form-input"
                      value={displayName}
                      onChange={(e) => {
                        const val = e.target.value;
                        setDisplayName(val);
                        const msg = validatePatientName(val);
                        setFieldErrors((prev) => {
                          const next = { ...prev };
                          if (msg) next.displayName = msg;
                          else delete next.displayName;
                          return next;
                        });
                      }}
                      onBlur={() => {
                        const msg = validatePatientName(displayName);
                        setFieldErrors((prev) => {
                          const next = { ...prev };
                          if (msg) next.displayName = msg;
                          else delete next.displayName;
                          return next;
                        });
                      }}
                      placeholder="Full patient name"
                      aria-required="true"
                      aria-invalid={Boolean(fieldErrors.displayName)}
                      aria-describedby={fieldErrors.displayName ? "wiz-name-err" : undefined}
                      required
                    />
                    {fieldErrors.displayName && (
                      <div id="wiz-name-err" className="form-error" role="alert">
                        {fieldErrors.displayName}
                      </div>
                    )}
                  </div>

                  <div className="form-field">
                    <label htmlFor="wiz-age" className="form-label">
                      Age (Years) <span aria-hidden="true" style={{ color: "#b91c1c" }}>*</span>
                    </label>
                    <input
                      id="wiz-age"
                      type="number"
                      min={0}
                      max={120}
                      className="form-input"
                      value={age}
                      onChange={(e) => {
                        const val = e.target.value;
                        setAge(val);
                        const msg = validatePatientAge(val);
                        setFieldErrors((prev) => {
                          const next = { ...prev };
                          if (msg) next.age = msg;
                          else delete next.age;
                          return next;
                        });
                      }}
                      onBlur={() => {
                        const msg = validatePatientAge(age);
                        setFieldErrors((prev) => {
                          const next = { ...prev };
                          if (msg) next.age = msg;
                          else delete next.age;
                          return next;
                        });
                      }}
                      placeholder="0–120"
                      aria-required="true"
                      aria-invalid={Boolean(fieldErrors.age)}
                      aria-describedby={fieldErrors.age ? "wiz-age-err" : undefined}
                      required
                    />
                    {fieldErrors.age && (
                      <div id="wiz-age-err" className="form-error" role="alert">
                        {fieldErrors.age}
                      </div>
                    )}
                  </div>

                  <div className="form-field">
                    <label htmlFor="wiz-sex" className="form-label">
                      Sex <span aria-hidden="true" style={{ color: "#b91c1c" }}>*</span>
                    </label>
                    <select
                      id="wiz-sex"
                      className="form-select"
                      value={sex}
                      onChange={(e) => setSex(e.target.value as SyntheticSex)}
                      aria-required="true"
                    >
                      <option value="FEMALE">Female</option>
                      <option value="MALE">Male</option>
                      <option value="OTHER">Other</option>
                      <option value="UNKNOWN">Unknown</option>
                    </select>
                  </div>

                  <div className="form-field">
                    <label htmlFor="wiz-dm" className="form-label">
                      Diabetes History <span aria-hidden="true" style={{ color: "#b91c1c" }}>*</span>
                    </label>
                    <select
                      id="wiz-dm"
                      className="form-select"
                      value={diabetesHistory}
                      onChange={(e) => setDiabetesHistory(e.target.value as HistoryResponse)}
                      aria-required="true"
                    >
                      <option value="YES">Yes</option>
                      <option value="NO">No</option>
                      <option value="UNKNOWN">Unknown</option>
                    </select>
                  </div>

                  <div className="form-field">
                    <label htmlFor="wiz-htn" className="form-label">
                      Hypertension History <span aria-hidden="true" style={{ color: "#b91c1c" }}>*</span>
                    </label>
                    <select
                      id="wiz-htn"
                      className="form-select"
                      value={hypertensionHistory}
                      onChange={(e) => setHypertensionHistory(e.target.value as HistoryResponse)}
                      aria-required="true"
                    >
                      <option value="YES">Yes</option>
                      <option value="NO">No</option>
                      <option value="UNKNOWN">Unknown</option>
                    </select>
                  </div>
                </div>

                <div className="toolbar" style={{ justifyContent: "space-between", marginTop: "16px" }}>
                  <Link to="/staff/patients" className="btn btn-secondary">
                    Cancel
                  </Link>
                  <Button
                    type="button"
                    onClick={() => {
                      if (validateStep1()) {
                        setError("");
                        setStep(2);
                      }
                    }}
                  >
                    Continue to Clinical Information
                  </Button>
                </div>
              </div>
            )}

            {step === 2 && (
              <div>
                <h4 style={{ marginTop: 0, marginBottom: "6px" }}>Step 2: Clinical Information</h4>

                <div className="form-field" style={{ maxWidth: "320px", marginBottom: "14px" }}>
                  <label htmlFor="wiz-observed-at" className="form-label">
                    Observation Date &amp; Time (Local)
                  </label>
                  <input
                    id="wiz-observed-at"
                    type="datetime-local"
                    className="form-input"
                    value={observedAt}
                    onChange={(e) => setObservedAt(e.target.value)}
                  />
                  {fieldErrors.observedAt && (
                    <div className="form-error">{fieldErrors.observedAt}</div>
                  )}
                </div>

                <ClinicalMeasurementForm
                  catalog={catalog}
                  values={values}
                  units={units}
                  fieldErrors={fieldErrors}
                  requiredTypes={REQUIRED_BASELINE_TYPES.filter(
                    (t) => !existingObsTypes.includes(t)
                  )}
                  idPrefix="wiz-obs"
                  instruction="Fields marked with * are required for complete registration. Leave unavailable optional measurements blank."
                  onValueChange={(obsType, nextVal) => {
                    setValues((prev) => ({ ...prev, [obsType]: nextVal }));
                  }}
                  onUnitChange={(obsType, nextUnit, convertedValue) => {
                    setUnits((prev) => ({ ...prev, [obsType]: nextUnit }));
                    if (convertedValue !== undefined) {
                      setValues((prev) => ({ ...prev, [obsType]: convertedValue }));
                    }
                  }}
                  onErrorChange={(obsType, errMsg) => {
                    setFieldErrors((prev) => {
                      const next = { ...prev };
                      if (errMsg) next[obsType] = errMsg;
                      else delete next[obsType];
                      return next;
                    });
                  }}
                />

                <div className="toolbar" style={{ justifyContent: "space-between", marginTop: "16px" }}>
                  <Button type="button" variant="secondary" onClick={() => setStep(1)}>
                    Previous
                  </Button>
                  <Button
                    type="button"
                    onClick={() => {
                      if (validateStep2()) {
                        setError("");
                        setStep(3);
                      }
                    }}
                  >
                    Continue to Review
                  </Button>
                </div>
              </div>
            )}

            {step === 3 && (
              <div>
                <h4 style={{ marginTop: 0 }}>Step 3: Review &amp; Register</h4>
                <div className="grid-two-col" style={{ marginBottom: "16px" }}>
                  <div className="card" style={{ marginBottom: 0 }}>
                    <h5 style={{ marginTop: 0 }}>Patient Profile</h5>
                    <p><strong>Name:</strong> {displayName}</p>
                    <p><strong>Age:</strong> {age} years</p>
                    <p><strong>Sex:</strong> {sex}</p>
                    <p><strong>Diabetes History:</strong> {diabetesHistory}</p>
                    <p><strong>Hypertension History:</strong> {hypertensionHistory}</p>
                  </div>
                  <div className="card" style={{ marginBottom: 0 }}>
                    <h5 style={{ marginTop: 0 }}>Clinical Measurements ({enteredObservations.length})</h5>
                    {enteredObservations.length === 0 ? (
                      <p className="muted-text">No new measurements entered.</p>
                    ) : (
                      <ul style={{ margin: 0, paddingLeft: "18px" }}>
                        {enteredObservations.map((o) => (
                          <li key={o.observation_type}>
                            <strong>{o.label}:</strong> {o.numeric_value} {o.unit}
                          </li>
                        ))}
                      </ul>
                    )}
                    {missingRequiredTypes.length > 0 && (
                      <AlertBanner tone="warning">
                        Missing required baseline fields for full completion:{" "}
                        {missingRequiredTypes.join(", ")}. You may still save an incomplete registration and finish later.
                      </AlertBanner>
                    )}
                  </div>
                </div>

                <div className="toolbar" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: "10px" }}>
                  <Button type="button" variant="secondary" onClick={() => setStep(2)}>
                    Previous
                  </Button>
                  <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
                    {!resumePatientId && (
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={submitting}
                        onClick={() => handleSubmit("INCOMPLETE")}
                      >
                        {submitting ? "Saving..." : "Save Incomplete Registration"}
                      </Button>
                    )}
                    <Button
                      type="button"
                      disabled={submitting || missingRequiredTypes.length > 0}
                      onClick={() => handleSubmit("COMPLETE")}
                    >
                      {submitting
                        ? "Saving..."
                        : resumePatientId
                        ? "Complete Registration"
                        : "Register Patient"}
                    </Button>
                  </div>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </AppShellLayout>
  );
}
