import type { ObservationCatalogItem } from "../types/clinical";

export function convertMeasurementValue(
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
  else if (obsType === "urine_creatinine" && fromUnit === "mmol/L") canonical = val * 11.312;

  if (obsType === "serum_creatinine" && toUnit === "µmol/L") return canonical * 88.4;
  if (obsType === "uacr" && toUnit === "mg/mmol") return canonical / 8.84;
  if (obsType === "blood_urea_nitrogen" && toUnit === "mmol/L") return canonical * 0.357;
  if (obsType === "serum_albumin" && toUnit === "g/L") return canonical * 10.0;
  if (obsType === "hba1c" && toUnit === "mmol/mol") return (canonical - 2.152) / 0.09148;
  if (obsType === "blood_glucose" && toUnit === "mmol/L") return canonical / 18.018;
  if (obsType === "uric_acid" && toUnit === "µmol/L") return canonical * 59.48;
  if (obsType === "urine_creatinine" && toUnit === "mmol/L") return canonical / 11.312;
  return canonical;
}

export function validateObservationInput(
  item: ObservationCatalogItem,
  rawValue: string,
  chosenUnit: string
): string | null {
  const trimmed = rawValue.trim();
  if (!trimmed) return null;

  const num = Number(trimmed);
  if (!Number.isFinite(num) || num < 0) {
    return `${item.label} must be a valid non-negative number.`;
  }

  const canonUnit = item.canonical_unit ?? item.unit;
  const canonVal = convertMeasurementValue(
    item.observation_type,
    num,
    chosenUnit,
    canonUnit
  );

  if (item.min_value !== undefined && item.max_value !== undefined) {
    if (canonVal < item.min_value || canonVal > item.max_value) {
      const precision = item.display_precision ?? 2;
      const minInUnit = convertMeasurementValue(
        item.observation_type,
        item.min_value,
        canonUnit,
        chosenUnit
      );
      const maxInUnit = convertMeasurementValue(
        item.observation_type,
        item.max_value,
        canonUnit,
        chosenUnit
      );
      const rangeStr =
        chosenUnit === canonUnit
          ? `${item.min_value}–${item.max_value} ${canonUnit}`
          : `${Number(minInUnit.toFixed(precision))}–${Number(maxInUnit.toFixed(precision))} ${chosenUnit} (${item.min_value}–${item.max_value} ${canonUnit})`;
      return `${item.label} must be between ${rangeStr}.`;
    }
  }
  return null;
}
