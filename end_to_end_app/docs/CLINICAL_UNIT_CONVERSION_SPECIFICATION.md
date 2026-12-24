# Clinical Unit Conversion Specification

**Application:** Jatayuu - CKD (Synthetic Research Prototype)
**Conversion Rule Version:** `ref-conv-v1`
**Authoritative Source:** `backend/app/core/clinical_catalog.py`

## 1. Conversion Policy

- Canonical storage: All `clinical_observations.numeric_value` and `clinical_observations.unit` values are persisted in the parameter's canonical unit.
- Provenance preservation: When a measurement is submitted (including in canonical or alternative units), the backend records `original_value`, `original_unit`, and `conversion_rule_version` (`ref-conv-v1`) on `clinical_observations` and in finalized assessment snapshots.
- Legacy records: Historical observations created before revision `b2c3d4e5f6a7` retain `NULL` for `original_value`, `original_unit`, and `conversion_rule_version`.
- Display: UI history tables and generated PDF reports display the canonical value alongside the originally entered value/unit when `original_unit` differs from the canonical `unit`.

## 2. Supported Conversions

| Parameter | Canonical Unit | Alternative Unit | Formula (`to_canonical`) | Formula (`from_canonical`) | Reference Basis |
|---|---|---|---|---|---|
| `serum_creatinine` | `mg/dL` | `µmol/L` (`umol/L`) | `value / 88.4` | `value * 88.4` | 1 mg/dL = 88.4 µmol/L (MW 113.12 g/mol) |
| `blood_urea_nitrogen` | `mg/dL` | `mmol/L` | `value / 0.357` | `value * 0.357` | 1 mg/dL BUN = 0.357 mmol/L urea equivalent |
| `uric_acid` | `mg/dL` | `µmol/L` (`umol/L`) | `value / 59.48` | `value * 59.48` | 1 mg/dL = 59.48 µmol/L |
| `uacr` | `mg/g` | `mg/mmol` | `value * 8.84` | `value / 8.84` | 1 mg/mmol = 8.84 mg/g (creatinine MW 113.12 g/mol) |
| `serum_albumin` | `g/dL` | `g/L` | `value / 10.0` | `value * 10.0` | 1 g/dL = 10 g/L |
| `blood_glucose` | `mg/dL` | `mmol/L` | `value * 18.018` | `value / 18.018` | 1 mmol/L = 18.018 mg/dL |
| `hba1c` | `%` | `mmol/mol` | `(0.09148 * value) + 2.152` | `(value - 2.152) / 0.09148` | IFCC–NGSP Master Equation |
| `potassium` | `mEq/L` | `mmol/L` | `value` (1:1) | `value` (1:1) | Monovalent ion: 1 mEq/L = 1 mmol/L |
| `sodium` | `mEq/L` | `mmol/L` | `value` (1:1) | `value` (1:1) | Monovalent ion: 1 mEq/L = 1 mmol/L |
| `egfr` | `mL/min/1.73m2` | *(fixed)* | `value` (1:1) | `value` (1:1) | Canonical only |
| `systolic_bp` | `mmHg` | *(fixed)* | `value` (1:1) | `value` (1:1) | Canonical only |
| `diastolic_bp` | `mmHg` | *(fixed)* | `value` (1:1) | `value` (1:1) | Canonical only |
| `bmi` | `kg/m2` | *(fixed)* | `value` (1:1) | `value` (1:1) | Canonical only |
