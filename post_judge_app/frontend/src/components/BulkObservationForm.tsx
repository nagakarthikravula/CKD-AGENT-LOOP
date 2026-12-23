import { useEffect, useState, type FormEvent } from "react";

import { AlertBanner, Button, StatusBadge } from "./ui/Primitives";
import {
  ApiClientError,
  createPatientObservationsBulk,
  getObservationCatalog,
} from "../services/api";
import type { ObservationCatalogItem, ObservationRecord } from "../types/clinical";
import { localInputToUtcIso, toLocalDateTimeInputValue } from "../utils/datetime";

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
  // Step 1: fromUnit -> canonical
  if (obsType === "serum_creatinine" && fromUnit === "µmol/L") canonical = val / 88.4;
  else if (obsType === "uacr" && fromUnit === "mg/mmol") canonical = val * 8.84;
  else if (obsType === "blood_urea_nitrogen" && fromUnit === "mmol/L") canonical = val / 0.357;
  else if (obsType === "serum_albumin" && fromUnit === "g/L") canonical = val / 10.0;
  else if (obsType === "hba1c" && fromUnit === "mmol/mol") canonical = 0.09148 * val + 2.152;
  else if (obsType === "blood_glucose" && fromUnit === "mmol/L") canonical = val * 18.018;
  else if (obsType === "uric_acid" && fromUnit === "µmol/L") canonical = val / 59.48;

  // Step 2: canonical -> toUnit
  if (obsType === "serum_creatinine" && toUnit === "µmol/L") return canonical * 88.4;
  if (obsType === "uacr" && toUnit === "mg/mmol") return canonical / 8.84;
  if (obsType === "blood_urea_nitrogen" && toUnit === "mmol/L") return canonical * 0.357;
  if (obsType === "serum_albumin" && toUnit === "g/L") return canonical * 10.0;
  if (obsType === "hba1c" && toUnit === "mmol/mol") return (canonical - 2.152) / 0.09148;
  if (obsType === "blood_glucose" && toUnit === "mmol/L") return canonical / 18.018;
  if (obsType === "uric_acid" && toUnit === "µmol/L") return canonical * 59.48;
  return canonical;
}

export function BulkObservationForm({
  patientId,
  catalog: initialCatalog,
  onSaved,
  submitLabel = "Save All Observations",
  requiredTypes = [],
}: {
  patientId: string;
  catalog?: ObservationCatalogItem[];
  onSaved?: (saved: ObservationRecord[]) => void | Promise<void>;
  submitLabel?: string;
  requiredTypes?: string[];
}) {
  const [fetchedCatalog, setFetchedCatalog] = useState<ObservationCatalogItem[]>([]);
  const catalog =
    initialCatalog && initialCatalog.length > 0 ? initialCatalog : fetchedCatalog;
  const [observedAt, setObservedAt] = useState(() => toLocalDateTimeInputValue());
  const [values, setValues] = useState<Record<string, string>>({});
  const [units, setUnits] = useState<Record<string, string>>({});
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  useEffect(() => {
    if (initialCatalog && initialCatalog.length > 0) return;
    let active = true;
    getObservationCatalog()
      .then((res) => {
        if (active) setFetchedCatalog(res);
      })
      .catch(() => {
        // handled on submit if empty
      });
    return () => {
      active = false;
    };
  }, [initialCatalog]);

  function getUnit(item: ObservationCatalogItem): string {
    return units[item.observation_type] ?? item.canonical_unit ?? item.unit;
  }

  function handleUnitChange(item: ObservationCatalogItem, nextUnit: string) {
    const prevUnit = getUnit(item);
    const raw = values[item.observation_type]?.trim() ?? "";
    setUnits((prev) => ({ ...prev, [item.observation_type]: nextUnit }));
    if (raw !== "") {
      const parsed = Number(raw);
      if (Number.isFinite(parsed)) {
        const converted = convertDisplayValue(
          item.observation_type,
          parsed,
          prevUnit,
          nextUnit
        );
        const prec = item.display_precision ?? 2;
        setValues((prev) => ({
          ...prev,
          [item.observation_type]: converted.toFixed(prec),
        }));
      }
    }
  }

  const enteredEntries = catalog.filter(
    (item) => (values[item.observation_type] ?? "").trim() !== ""
  );

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError("");
    setSuccess("");
    setFieldErrors({});

    if (enteredEntries.length === 0) {
      setError("Enter at least one available clinical measurement before saving.");
      return;
    }

    let utcIso: string;
    try {
      utcIso = localInputToUtcIso(observedAt);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid observation date/time.");
      return;
    }

    const nextFieldErrors: Record<string, string> = {};
    const payloadEntries: Array<{
      observation_type: string;
      numeric_value: number;
      is_missing: boolean;
      unit: string;
    }> = [];

    for (const item of enteredEntries) {
      const rawStr = values[item.observation_type].trim();
      const num = Number(rawStr);
      if (!Number.isFinite(num) || num < 0) {
        nextFieldErrors[item.observation_type] = "Enter a valid non-negative number.";
        continue;
      }
      const chosenUnit = getUnit(item);
      const canonUnit = item.canonical_unit ?? item.unit;
      const canonVal = convertDisplayValue(
        item.observation_type,
        num,
        chosenUnit,
        canonUnit
      );
      if (
        item.min_value !== undefined &&
        item.max_value !== undefined &&
        (canonVal < item.min_value || canonVal > item.max_value)
      ) {
        nextFieldErrors[item.observation_type] =
          `Must be between ${item.min_value} and ${item.max_value} ${canonUnit}.`;
        continue;
      }
      payloadEntries.push({
        observation_type: item.observation_type,
        numeric_value: num,
        is_missing: false,
        unit: chosenUnit,
      });
    }

    if (Object.keys(nextFieldErrors).length > 0) {
      setFieldErrors(nextFieldErrors);
      setError("Correct the highlighted measurement values before saving.");
      return;
    }

    setSaving(true);
    try {
      const saved = await createPatientObservationsBulk(patientId, {
        observed_at: utcIso,
        entries: payloadEntries,
      });
      setValues({});
      setSuccess(
        `Saved ${saved.length} clinical observation${saved.length === 1 ? "" : "s"}.`
      );
      if (onSaved) {
        await onSaved(saved);
      }
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Failed to save clinical observations."
      );
    } finally {
      setSaving(false);
    }
  }

  const grouped = CATEGORY_ORDER.map((cat) => ({
    category: cat,
    items: catalog.filter((c) => (c.category ?? "Other Clinical Parameters") === cat),
  })).filter((g) => g.items.length > 0);

  return (
    <form onSubmit={(e) => void handleSubmit(e)} noValidate>
      {error && <AlertBanner tone="error">{error}</AlertBanner>}
      {success && <AlertBanner tone="success">{success}</AlertBanner>}

      <div
        className="form-field"
        style={{ maxWidth: "320px", marginBottom: "14px" }}
      >
        <label className="form-label" htmlFor="bulk-observed-at">
          Observation Date &amp; Time (Local)
        </label>
        <input
          id="bulk-observed-at"
          type="datetime-local"
          className="form-input"
          value={observedAt}
          onChange={(e) => setObservedAt(e.target.value)}
          required
        />
      </div>

      {grouped.map((group) => (
        <div
          key={group.category}
          style={{
            marginBottom: "14px",
            border: "1px solid var(--color-border)",
            borderRadius: "8px",
            padding: "12px",
            background: "#fafdfb",
          }}
        >
          <h4 style={{ margin: "0 0 10px", color: "var(--color-primary)", fontSize: "0.95rem" }}>
            {group.category}
          </h4>
          <div className="grid-two-col" style={{ gap: "10px" }}>
            {group.items.map((item) => {
              const unitList = item.supported_units ?? [item.unit];
              const currentUnit = getUnit(item);
              const fieldErr = fieldErrors[item.observation_type];
              return (
                <div key={item.observation_type} className="form-field" style={{ marginBottom: 0 }}>
                  <label
                    className="form-label"
                    htmlFor={`bulk-obs-${item.observation_type}`}
                    style={{ display: "flex", justifyContent: "space-between", fontSize: "0.84rem" }}
                  >
                    <span>
                      {item.label}{" "}
                      {requiredTypes.includes(item.observation_type) ? (
                        <strong style={{ color: "var(--color-danger, #b91c1c)" }}>* (Required)</strong>
                      ) : (
                        <span className="muted-text">(Optional)</span>
                      )}
                    </span>
                    {item.min_value !== undefined && item.max_value !== undefined && (
                      <span className="muted-text">
                        {item.min_value}–{item.max_value} {item.canonical_unit ?? item.unit}
                      </span>
                    )}
                  </label>
                  <div style={{ display: "flex", gap: "6px" }}>
                    <input
                      id={`bulk-obs-${item.observation_type}`}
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
                          background: "#f1f5f9",
                          display: "inline-flex",
                          alignItems: "center",
                          fontSize: "0.82rem",
                        }}
                      >
                        {currentUnit}
                      </span>
                    )}
                  </div>
                  {fieldErr && (
                    <div style={{ color: "#b91c1c", fontSize: "0.78rem", marginTop: "3px" }}>
                      {fieldErr}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      ))}

      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: "10px",
        }}
      >
        <StatusBadge tone={enteredEntries.length > 0 ? "info" : "warning"}>
          {enteredEntries.length} parameter{enteredEntries.length === 1 ? "" : "s"} ready to save
        </StatusBadge>
        <Button type="submit" disabled={saving}>
          {saving ? "Saving..." : submitLabel}
        </Button>
      </div>
    </form>
  );
}
