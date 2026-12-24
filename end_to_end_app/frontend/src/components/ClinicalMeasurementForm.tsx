import type { ObservationCatalogItem, PreviousObservationItem } from "../types/clinical";
import { convertMeasurementValue, validateObservationInput } from "../utils/observationValidation";

const CLINICAL_CATEGORY_ORDER = [
  "Kidney Function",
  "Urine Measurements",
  "Metabolic Measurements",
  "Electrolytes",
  "Blood Pressure",
  "Other Clinical Parameters",
];

function formatPreviousRef(prev: PreviousObservationItem): string {
  const val = prev.original_value ?? prev.numeric_value;
  const unit = prev.original_unit ?? prev.unit ?? "";
  const dateStr = new Date(prev.observed_at).toLocaleDateString(undefined, {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
  return `Previous: ${val} ${unit} · ${dateStr}`;
}

export function ClinicalMeasurementForm({
  catalog,
  values,
  units,
  fieldErrors,
  requiredTypes = [],
  previousObservations,
  idPrefix = "meas",
  instruction,
  disabled = false,
  onValueChange,
  onUnitChange,
  onErrorChange,
}: {
  catalog: ObservationCatalogItem[];
  values: Record<string, string>;
  units: Record<string, string>;
  fieldErrors: Record<string, string>;
  requiredTypes?: string[];
  previousObservations?: Record<string, PreviousObservationItem>;
  idPrefix?: string;
  instruction?: string;
  disabled?: boolean;
  onValueChange: (obsType: string, nextVal: string) => void;
  onUnitChange: (obsType: string, nextUnit: string, convertedValue?: string) => void;
  onErrorChange: (obsType: string, errorMsg: string) => void;
}) {
  const grouped = CLINICAL_CATEGORY_ORDER.map((cat) => ({
    category: cat,
    items: catalog.filter((c) => (c.category ?? "Other Clinical Parameters") === cat),
  })).filter((g) => g.items.length > 0);

  function getUnit(item: ObservationCatalogItem): string {
    return units[item.observation_type] ?? item.canonical_unit ?? item.unit;
  }

  function handleUnitSwitch(item: ObservationCatalogItem, nextUnit: string) {
    const prevUnit = getUnit(item);
    const raw = (values[item.observation_type] ?? "").trim();
    if (raw !== "") {
      const parsed = Number(raw);
      if (Number.isFinite(parsed)) {
        const converted = convertMeasurementValue(
          item.observation_type,
          parsed,
          prevUnit,
          nextUnit
        );
        const prec = item.display_precision ?? 2;
        const convertedStr = converted.toFixed(prec);
        onUnitChange(item.observation_type, nextUnit, convertedStr);
        onErrorChange(
          item.observation_type,
          validateObservationInput(item, convertedStr, nextUnit) ?? ""
        );
        return;
      }
    }
    onUnitChange(item.observation_type, nextUnit);
    if (raw !== "") {
      onErrorChange(item.observation_type, validateObservationInput(item, raw, nextUnit) ?? "");
    }
  }

  return (
    <div>
      {instruction && (
        <p className="muted-text" style={{ marginTop: 0, marginBottom: "12px", fontSize: "0.88rem" }}>
          {instruction}
        </p>
      )}

      {grouped.map((group) => (
        <div
          key={group.category}
          style={{
            marginBottom: "14px",
            border: "1px solid var(--color-border)",
            borderRadius: "8px",
            padding: "14px",
            background: "#fafdfb",
          }}
        >
          <h4 style={{ margin: "0 0 12px", color: "var(--color-primary)", fontSize: "0.95rem" }}>
            {group.category}
          </h4>

          <div className="form-grid-equal">
            {group.items.map((item) => {
              const unitList = item.supported_units ?? [item.unit];
              const currentUnit = getUnit(item);
              const fieldErr = fieldErrors[item.observation_type];
              const isReq = requiredTypes.includes(item.observation_type);
              const prevItem = previousObservations?.[item.observation_type];
              const inputId = `${idPrefix}-${item.observation_type}`;
              const errId = `${idPrefix}-err-${item.observation_type}`;

              return (
                <div key={item.observation_type} className="form-field" style={{ marginBottom: 0 }}>
                  <label className="form-label" htmlFor={inputId}>
                    {item.label}
                    {isReq && (
                      <span aria-hidden="true" style={{ color: "#b91c1c", marginLeft: "4px" }}>
                        *
                      </span>
                    )}
                  </label>

                  <div className="measurement-input-row">
                    <input
                      id={inputId}
                      type="number"
                      step="any"
                      className="form-input"
                      placeholder="Enter value"
                      disabled={disabled}
                      aria-required={isReq || undefined}
                      aria-invalid={Boolean(fieldErr)}
                      aria-describedby={fieldErr ? errId : undefined}
                      value={values[item.observation_type] ?? ""}
                      onChange={(e) => {
                        const nextVal = e.target.value;
                        onValueChange(item.observation_type, nextVal);
                        onErrorChange(
                          item.observation_type,
                          validateObservationInput(item, nextVal, currentUnit) ?? ""
                        );
                      }}
                    />

                    {unitList.length > 1 ? (
                      <select
                        aria-label={`Unit for ${item.label}`}
                        className="form-select"
                        disabled={disabled}
                        value={currentUnit}
                        onChange={(e) => handleUnitSwitch(item, e.target.value)}
                      >
                        {unitList.map((u) => (
                          <option key={u} value={u}>
                            {u}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span
                        className="measurement-unit-static"
                        title={currentUnit}
                        aria-label={`Unit: ${currentUnit}`}
                      >
                        {currentUnit}
                      </span>
                    )}
                  </div>

                  {prevItem && prevItem.numeric_value !== null && (
                    <div className="measurement-prev-ref">{formatPreviousRef(prevItem)}</div>
                  )}

                  {fieldErr && (
                    <div
                      id={errId}
                      role="alert"
                      style={{ color: "#b91c1c", fontSize: "0.78rem", marginTop: "4px" }}
                    >
                      {fieldErr}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}
