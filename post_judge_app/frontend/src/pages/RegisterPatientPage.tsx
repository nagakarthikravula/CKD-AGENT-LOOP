import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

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

const REQUIRED_BASELINE_TYPES = ["serum_creatinine", "systolic_bp", "diastolic_bp"];
const CATEGORY_ORDER = [
  "Kidney Function",
  "Urine Measurements",
  "Metabolic Measurements",
  "Electrolytes",
  "Blood Pressure",
  "Other Clinical Parameters",
];

function convertDisplayValue(
  obsType: string,
  val: number,
  fromUnit: string,
  toUnit: string
): number {
  if (fromUnit === toUnit) return val;
  let canonical = val;
  if (obsType === "serum_creatinine" && fromUnit === "µmol/L") canonical = val / 88.4;
  else if (obsType === "uacr" && fromUnit === "mg/mmol") canonical = val * 8.84;
  else if (obsType === "blood_urea_nitrogen" && fromUnit === "mmol/L") canonical = val / 0.357;
  else if (obsType === "serum_albumin" && fromUnit === "g/L") canonical = val / 10.0;
  else if (obsType === "hba1c" && fromUnit === "mmol/mol") canonical = 0.09148 * val + 2.152;
  else if (obsType === "blood_glucose" && fromUnit === "mmol/L") canonical = val * 18.018;
  else if (obsType === "uric_acid" && fromUnit === "µmol/L") canonical = val / 59.48;

  if (obsType === "serum_creatinine" && toUnit === "µmol/L") return canonical * 88.4;
  if (obsType === "uacr" && toUnit === "mg/mmol") return canonical / 8.84;
  if (obsType === "blood_urea_nitrogen" && toUnit === "mmol/L") return canonical * 0.357;
  if (obsType === "serum_albumin" && toUnit === "g/L") return canonical * 10.0;
  if (obsType === "hba1c" && toUnit === "mmol/mol") return (canonical - 2.152) / 0.09148;
  if (obsType === "blood_glucose" && toUnit === "mmol/L") return canonical / 18.018;
  if (obsType === "uric_acid" && toUnit === "µmol/L") return canonical * 59.48;
  return canonical;
}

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

  const grouped = useMemo(() => {
    const groups: Record<string, ObservationCatalogItem[]> = {};
    for (const item of catalog) {
      const cat = item.category || "Other Clinical Parameters";
      if (!groups[cat]) groups[cat] = [];
      groups[cat].push(item);
    }
    return CATEGORY_ORDER.filter((c) => groups[c]?.length).map((c) => ({
      category: c,
      items: groups[c],
    }));
  }, [catalog]);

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
    if (displayName.trim().length < 2) {
      errs.displayName = "Patient name must be at least 2 characters.";
    }
    const parsedAge = Number(age);
    if (!age.trim() || !Number.isInteger(parsedAge) || parsedAge < 0 || parsedAge > 120) {
      errs.age = "Enter a valid age between 0 and 120.";
    }
    setFieldErrors(errs);
    return Object.keys(errs).length === 0;
  }

  function validateStep2(): boolean {
    const errs: Record<string, string> = {};
    for (const item of catalog) {
      const raw = (values[item.observation_type] ?? "").trim();
      if (!raw) continue;
      const num = Number(raw);
      if (!Number.isFinite(num) || num < 0) {
        errs[item.observation_type] = "Enter a valid non-negative number.";
        continue;
      }
      const chosenUnit = units[item.observation_type] || item.canonical_unit || item.unit;
      const canonUnit = item.canonical_unit ?? item.unit;
      const canonicalVal = convertDisplayValue(item.observation_type, num, chosenUnit, canonUnit);
      if (item.min_value !== undefined && canonicalVal < item.min_value) {
        errs[item.observation_type] = `Below minimum (${item.min_value} ${canonUnit}).`;
      } else if (item.max_value !== undefined && canonicalVal > item.max_value) {
        errs[item.observation_type] = `Exceeds maximum (${item.max_value} ${canonUnit}).`;
      }
    }
    if (enteredObservations.length > 0 && !observedAt) {
      errs.observedAt = "Select the date and time when measurements were taken.";
    }
    setFieldErrors(errs);
    return Object.keys(errs).length === 0;
  }

  function handleUnitChange(item: ObservationCatalogItem, nextUnit: string) {
    const prevUnit = units[item.observation_type] || item.canonical_unit || item.unit;
    setUnits((prev) => ({ ...prev, [item.observation_type]: nextUnit }));
    const raw = (values[item.observation_type] ?? "").trim();
    if (!raw) return;
    const num = Number(raw);
    if (!Number.isFinite(num)) return;
    const converted = convertDisplayValue(item.observation_type, num, prevUnit, nextUnit);
    const precision = item.display_precision ?? 2;
    setValues((prev) => ({
      ...prev,
      [item.observation_type]: Number(converted.toFixed(Math.max(precision, 2))).toString(),
    }));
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
                <h4 style={{ marginTop: 0 }}>Step 1: Patient Details</h4>
                <div className="grid-two-col">
                  <div className="form-field">
                    <label htmlFor="wiz-name" className="form-label">
                      Patient Name <strong style={{ color: "#b91c1c" }}>*</strong>
                    </label>
                    <input
                      id="wiz-name"
                      className="form-input"
                      value={displayName}
                      onChange={(e) => setDisplayName(e.target.value)}
                      placeholder="Full synthetic name"
                      required
                    />
                    {fieldErrors.displayName && (
                      <div className="form-error">{fieldErrors.displayName}</div>
                    )}
                  </div>

                  <div className="form-field">
                    <label htmlFor="wiz-age" className="form-label">
                      Age (Years) <strong style={{ color: "#b91c1c" }}>*</strong>
                    </label>
                    <input
                      id="wiz-age"
                      type="number"
                      min={0}
                      max={120}
                      className="form-input"
                      value={age}
                      onChange={(e) => setAge(e.target.value)}
                      placeholder="0–120"
                      required
                    />
                    {fieldErrors.age && <div className="form-error">{fieldErrors.age}</div>}
                  </div>

                  <div className="form-field">
                    <label htmlFor="wiz-sex" className="form-label">
                      Sex <strong style={{ color: "#b91c1c" }}>*</strong>
                    </label>
                    <select
                      id="wiz-sex"
                      className="form-select"
                      value={sex}
                      onChange={(e) => setSex(e.target.value as SyntheticSex)}
                    >
                      <option value="FEMALE">Female</option>
                      <option value="MALE">Male</option>
                      <option value="OTHER">Other</option>
                      <option value="UNKNOWN">Unknown</option>
                    </select>
                  </div>

                  <div className="form-field">
                    <label htmlFor="wiz-dm" className="form-label">
                      Diabetes History <strong style={{ color: "#b91c1c" }}>*</strong>
                    </label>
                    <select
                      id="wiz-dm"
                      className="form-select"
                      value={diabetesHistory}
                      onChange={(e) => setDiabetesHistory(e.target.value as HistoryResponse)}
                    >
                      <option value="YES">Yes</option>
                      <option value="NO">No</option>
                      <option value="UNKNOWN">Unknown</option>
                    </select>
                  </div>

                  <div className="form-field">
                    <label htmlFor="wiz-htn" className="form-label">
                      Hypertension History <strong style={{ color: "#b91c1c" }}>*</strong>
                    </label>
                    <select
                      id="wiz-htn"
                      className="form-select"
                      value={hypertensionHistory}
                      onChange={(e) => setHypertensionHistory(e.target.value as HistoryResponse)}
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
                <h4 style={{ marginTop: 0 }}>Step 2: Clinical Information</h4>
                <p className="muted-text" style={{ marginTop: 0 }}>
                  Baseline measurements required for complete registration: <strong>Serum Creatinine</strong>,{" "}
                  <strong>Systolic Blood Pressure</strong>, and <strong>Diastolic Blood Pressure</strong>. Leave unavailable optional fields blank.
                </p>

                <div className="form-field" style={{ maxWidth: "320px", marginBottom: "18px" }}>
                  <label htmlFor="wiz-observed-at" className="form-label">
                    Observation Date &amp; Time (Local IST)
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

                {grouped.map((group) => (
                  <div key={group.category} className="card" style={{ marginBottom: "14px", padding: "14px" }}>
                    <h5 style={{ margin: "0 0 10px", color: "var(--color-primary)" }}>
                      {group.category}
                    </h5>
                    <div className="grid-two-col" style={{ gap: "12px" }}>
                      {group.items.map((item) => {
                        const unitList = item.supported_units?.length
                          ? item.supported_units
                          : [item.canonical_unit ?? item.unit];
                        const currentUnit =
                          units[item.observation_type] || item.canonical_unit || item.unit;
                        const isReq = REQUIRED_BASELINE_TYPES.includes(item.observation_type);
                        const alreadyRecorded = existingObsTypes.includes(item.observation_type);
                        return (
                          <div key={item.observation_type} className="form-field" style={{ marginBottom: 0 }}>
                            <label
                              htmlFor={`wiz-obs-${item.observation_type}`}
                              className="form-label"
                              style={{ display: "flex", justifyContent: "space-between", fontSize: "0.85rem" }}
                            >
                              <span>
                                {item.label}{" "}
                                {isReq ? (
                                  alreadyRecorded ? (
                                    <span className="muted-text">(Recorded)</span>
                                  ) : (
                                    <strong style={{ color: "#b91c1c" }}>* (Required)</strong>
                                  )
                                ) : (
                                  <span className="muted-text">(Optional)</span>
                                )}
                              </span>
                            </label>
                            <div style={{ display: "flex", gap: "6px" }}>
                              <input
                                id={`wiz-obs-${item.observation_type}`}
                                type="number"
                                step="any"
                                className="form-input"
                                placeholder="Blank if unavailable"
                                value={values[item.observation_type] ?? ""}
                                onChange={(e) =>
                                  setValues((prev) => ({
                                    ...prev,
                                    [item.observation_type]: e.target.value,
                                  }))
                                }
                              />
                              {unitList.length > 1 ? (
                                <select
                                  aria-label={`Unit for ${item.label}`}
                                  className="form-select"
                                  style={{ width: "110px", flexShrink: 0 }}
                                  value={currentUnit}
                                  onChange={(e) => handleUnitChange(item, e.target.value)}
                                >
                                  {unitList.map((u) => (
                                    <option key={u} value={u}>
                                      {u}
                                    </option>
                                  ))}
                                </select>
                              ) : (
                                <span
                                  className="form-input"
                                  style={{
                                    width: "110px",
                                    flexShrink: 0,
                                    background: "var(--color-bg-soft)",
                                    color: "var(--color-text-muted)",
                                    fontSize: "0.82rem",
                                    display: "flex",
                                    alignItems: "center",
                                  }}
                                >
                                  {currentUnit}
                                </span>
                              )}
                            </div>
                            {fieldErrors[item.observation_type] && (
                              <div className="form-error">{fieldErrors[item.observation_type]}</div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ))}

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
