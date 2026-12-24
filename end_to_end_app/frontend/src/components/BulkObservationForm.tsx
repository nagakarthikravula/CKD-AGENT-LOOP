import { useEffect, useState, type FormEvent } from "react";

import { ClinicalMeasurementForm } from "./ClinicalMeasurementForm";
import { AlertBanner, Button, StatusBadge } from "./ui/Primitives";
import {
  ApiClientError,
  createPatientObservationsBulk,
  getObservationCatalog,
  getPatientPreviousObservations,
} from "../services/api";
import type {
  ObservationCatalogItem,
  ObservationRecord,
  PreviousObservationItem,
} from "../types/clinical";
import { localInputToUtcIso, toLocalDateTimeInputValue } from "../utils/datetime";
import { validateObservationInput } from "../utils/observationValidation";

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
  const [mountTimeMs] = useState(() => Date.now());
  const [values, setValues] = useState<Record<string, string>>({});
  const [units, setUnits] = useState<Record<string, string>>({});
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [previousObs, setPreviousObs] = useState<Record<string, PreviousObservationItem>>({});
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

  useEffect(() => {
    if (!patientId) return;
    let asOfIso: string | undefined;
    try {
      asOfIso = localInputToUtcIso(observedAt);
    } catch {
      asOfIso = undefined;
    }
    const controller = new AbortController();
    getPatientPreviousObservations(patientId, asOfIso, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setPreviousObs(res.items);
        }
      })
      .catch(() => {
        // Previous reference is informational; keep form usable if unavailable.
      });
    return () => controller.abort();
  }, [patientId, observedAt]);

  function getUnit(item: ObservationCatalogItem): string {
    return units[item.observation_type] ?? item.canonical_unit ?? item.unit;
  }

  const isHistoricalEntry = (() => {
    try {
      const chosen = new Date(localInputToUtcIso(observedAt)).getTime();
      return mountTimeMs - chosen > 24 * 60 * 60 * 1000;
    } catch {
      return false;
    }
  })();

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
      const chosenUnit = getUnit(item);
      const errMsg = validateObservationInput(item, rawStr, chosenUnit);
      if (errMsg) {
        nextFieldErrors[item.observation_type] = errMsg;
        continue;
      }
      payloadEntries.push({
        observation_type: item.observation_type,
        numeric_value: Number(rawStr),
        is_missing: false,
        unit: chosenUnit,
      });
    }

    if (Object.keys(nextFieldErrors).length > 0) {
      setFieldErrors(nextFieldErrors);
      const firstKey = Object.keys(nextFieldErrors)[0];
      setError(`Cannot save observations: ${nextFieldErrors[firstKey]}`);
      document.getElementById(`bulk-obs-${firstKey}`)?.focus();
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

  return (
    <form onSubmit={(e) => void handleSubmit(e)} noValidate>
      {error && <AlertBanner tone="error">{error}</AlertBanner>}
      {success && <AlertBanner tone="success">{success}</AlertBanner>}

      <div className="form-field" style={{ maxWidth: "340px", marginBottom: "10px" }}>
        <label className="form-label" htmlFor="bulk-observed-at">
          Observation Date &amp; Time (Local)
          <span aria-hidden="true" style={{ color: "#b91c1c", marginLeft: "4px" }}>
            *
          </span>
        </label>
        <input
          id="bulk-observed-at"
          type="datetime-local"
          className="form-input"
          value={observedAt}
          onChange={(e) => setObservedAt(e.target.value)}
          required
        />
        <div className="muted-text" style={{ fontSize: "0.78rem", marginTop: "4px" }}>
          Choose when these measurements were originally observed.
        </div>
      </div>

      {isHistoricalEntry && (
        <AlertBanner tone="info">
          Historical entry: measurements will be saved under the selected past observation date while preserving today&apos;s server recording timestamp.
        </AlertBanner>
      )}

      <ClinicalMeasurementForm
        catalog={catalog}
        values={values}
        units={units}
        fieldErrors={fieldErrors}
        requiredTypes={requiredTypes}
        previousObservations={previousObs}
        idPrefix="bulk-obs"
        instruction="Enter available clinical measurements. Leave unavailable measurements blank."
        disabled={saving}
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
          if (!errMsg) setError("");
        }}
      />

      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: "10px",
          marginTop: "6px",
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
