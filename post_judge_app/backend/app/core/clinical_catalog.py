from dataclasses import dataclass
import math
from typing import Callable, Optional


CONVERSION_RULE_VERSION = "ref-conv-v1"
CATALOG_RULE_REVISION = "ref-cat-v1"
REGISTRATION_REQUIRED_PARAMETERS: tuple[str, ...] = (
    "serum_creatinine",
    "systolic_bp",
    "diastolic_bp",
)


@dataclass(frozen=True)
class UnitConversionSpec:
    unit: str
    to_canonical: Callable[[float], float]
    from_canonical: Callable[[float], float]
    factor_note: str


@dataclass(frozen=True)
class ClinicalParameterSpec:
    observation_type: str
    label: str
    description: str
    category: str
    canonical_unit: str
    supported_units: tuple[str, ...]
    conversions: dict[str, UnitConversionSpec]
    display_precision: int
    min_value: float
    max_value: float
    rule_source: str
    limitations: str
    data_type: str = "float"
    bounds_inclusive: bool = True
    missing_policy: str = "PRESERVE_MISSING_NO_ZERO_IMPUTATION"
    observation_required: bool = False
    assessment_required: bool = False
    prediction_requirement_status: str = "UNCONFIRMED_AWAITING_MODEL_CONTRACT"
    rule_revision: str = CATALOG_RULE_REVISION


def _identity(v: float) -> float:
    return v


UNIT_ALIASES: dict[str, str] = {
    "umol/l": "µmol/L",
    "µmol/l": "µmol/L",
    "μmol/l": "µmol/L",
    "mg/dl": "mg/dL",
    "g/dl": "g/dL",
    "g/l": "g/L",
    "mg/g": "mg/g",
    "mg/mmol": "mg/mmol",
    "ug/ml": "ug/mL",
    "µg/ml": "ug/mL",
    "μg/ml": "ug/mL",
    "mg/l": "mg/L",
    "mmol/l": "mmol/L",
    "meq/l": "mEq/L",
    "mmol/mol": "mmol/mol",
    "%": "%",
    "mmhg": "mmHg",
    "kg/m2": "kg/m2",
    "kg/m²": "kg/m2",
    "ml/min/1.73m2": "mL/min/1.73m2",
    "ml/min/1.73 m2": "mL/min/1.73m2",
    "ml/min/1.73 m²": "mL/min/1.73m2",
}


def normalize_unit_symbol(raw_unit: str) -> str:
    cleaned = raw_unit.strip()
    return UNIT_ALIASES.get(cleaned.lower(), cleaned)


CLINICAL_PARAMETERS: dict[str, ClinicalParameterSpec] = {
    "serum_creatinine": ClinicalParameterSpec(
        observation_type="serum_creatinine",
        label="Serum Creatinine",
        description="Serum creatinine concentration used to assess kidney filtration.",
        category="Kidney Function",
        canonical_unit="mg/dL",
        supported_units=("mg/dL", "µmol/L"),
        conversions={
            "mg/dL": UnitConversionSpec("mg/dL", _identity, _identity, "Canonical (1:1)"),
            "µmol/L": UnitConversionSpec(
                "µmol/L",
                lambda v: v / 88.4,
                lambda v: v * 88.4,
                "1 mg/dL = 88.4 µmol/L (MW 113.12 g/mol)",
            ),
        },
        display_precision=2,
        min_value=0.05,
        max_value=30.0,
        rule_source="KDIGO / Clinical Chemistry plausibility bounds",
        limitations="Input validity bounds only; not a healthy reference interval or model contract.",
    ),
    "egfr": ClinicalParameterSpec(
        observation_type="egfr",
        label="eGFR",
        description="Estimated glomerular filtration rate normalized to body surface area.",
        category="Kidney Function",
        canonical_unit="mL/min/1.73m2",
        supported_units=("mL/min/1.73m2",),
        conversions={
            "mL/min/1.73m2": UnitConversionSpec(
                "mL/min/1.73m2", _identity, _identity, "Canonical (1:1)"
            ),
        },
        display_precision=1,
        min_value=1.0,
        max_value=200.0,
        rule_source="KDIGO CKD staging plausibility bounds",
        limitations="Input validity bounds only; equations vary by laboratory.",
    ),
    "blood_urea_nitrogen": ClinicalParameterSpec(
        observation_type="blood_urea_nitrogen",
        label="Blood Urea Nitrogen (BUN)",
        description="Nitrogen component of serum urea.",
        category="Kidney Function",
        canonical_unit="mg/dL",
        supported_units=("mg/dL", "mmol/L"),
        conversions={
            "mg/dL": UnitConversionSpec("mg/dL", _identity, _identity, "Canonical (1:1)"),
            "mmol/L": UnitConversionSpec(
                "mmol/L",
                lambda v: v / 0.357,
                lambda v: v * 0.357,
                "1 mg/dL BUN = 0.357 mmol/L urea equivalent",
            ),
        },
        display_precision=1,
        min_value=1.0,
        max_value=250.0,
        rule_source="Clinical Chemistry plausibility bounds",
        limitations="mmol/L represents urea equivalent converted via 0.357 factor.",
    ),
    "uric_acid": ClinicalParameterSpec(
        observation_type="uric_acid",
        label="Uric Acid",
        description="Serum uric acid concentration.",
        category="Kidney Function",
        canonical_unit="mg/dL",
        supported_units=("mg/dL", "µmol/L"),
        conversions={
            "mg/dL": UnitConversionSpec("mg/dL", _identity, _identity, "Canonical (1:1)"),
            "µmol/L": UnitConversionSpec(
                "µmol/L",
                lambda v: v / 59.48,
                lambda v: v * 59.48,
                "1 mg/dL = 59.48 µmol/L",
            ),
        },
        display_precision=2,
        min_value=0.5,
        max_value=30.0,
        rule_source="Clinical Chemistry plausibility bounds",
        limitations="Input validity bounds only.",
    ),
    "uacr": ClinicalParameterSpec(
        observation_type="uacr",
        label="Urine Albumin-to-Creatinine Ratio (UACR)",
        description="Ratio of urine albumin to urine creatinine.",
        category="Urine Measurements",
        canonical_unit="mg/g",
        supported_units=("mg/g", "mg/mmol"),
        conversions={
            "mg/g": UnitConversionSpec("mg/g", _identity, _identity, "Canonical (1:1)"),
            "mg/mmol": UnitConversionSpec(
                "mg/mmol",
                lambda v: v * 8.84,
                lambda v: v / 8.84,
                "1 mg/mmol = 8.84 mg/g (creatinine MW 113.12 g/mol)",
            ),
        },
        display_precision=1,
        min_value=0.0,
        max_value=20000.0,
        rule_source="KDIGO albuminuria plausibility bounds",
        limitations="Input validity bounds only; nephrotic-range elevations permitted.",
    ),
    "urine_albumin": ClinicalParameterSpec(
        observation_type="urine_albumin",
        label="Urine Albumin Concentration",
        description="Direct urine albumin concentration (distinct from UACR).",
        category="Urine Measurements",
        canonical_unit="ug/mL",
        supported_units=("ug/mL", "mg/L"),
        conversions={
            "ug/mL": UnitConversionSpec("ug/mL", _identity, _identity, "Canonical (1:1)"),
            "mg/L": UnitConversionSpec("mg/L", _identity, _identity, "1 mg/L = 1 ug/mL"),
        },
        display_precision=1,
        min_value=0.0,
        max_value=20000.0,
        rule_source="Published model feature contract & nephrotic plausibility bounds",
        limitations="Input validity bounds only; distinct from UACR.",
    ),
    "urine_creatinine": ClinicalParameterSpec(
        observation_type="urine_creatinine",
        label="Urine Creatinine Concentration",
        description="Direct urine creatinine concentration (distinct from serum creatinine).",
        category="Urine Measurements",
        canonical_unit="mg/dL",
        supported_units=("mg/dL", "mmol/L"),
        conversions={
            "mg/dL": UnitConversionSpec("mg/dL", _identity, _identity, "Canonical (1:1)"),
            "mmol/L": UnitConversionSpec(
                "mmol/L",
                lambda v: v * 11.312,
                lambda v: v / 11.312,
                "1 mmol/L = 11.312 mg/dL (MW 113.12 g/mol)",
            ),
        },
        display_precision=1,
        min_value=1.0,
        max_value=1000.0,
        rule_source="Published model feature contract & urine chemistry bounds",
        limitations="Input validity bounds only; distinct from serum creatinine.",
    ),
    "serum_albumin": ClinicalParameterSpec(
        observation_type="serum_albumin",
        label="Serum Albumin",
        description="Serum albumin protein concentration.",
        category="Metabolic Measurements",
        canonical_unit="g/dL",
        supported_units=("g/dL", "g/L"),
        conversions={
            "g/dL": UnitConversionSpec("g/dL", _identity, _identity, "Canonical (1:1)"),
            "g/L": UnitConversionSpec(
                "g/L",
                lambda v: v / 10.0,
                lambda v: v * 10.0,
                "1 g/dL = 10 g/L",
            ),
        },
        display_precision=2,
        min_value=0.5,
        max_value=8.0,
        rule_source="Clinical Chemistry plausibility bounds",
        limitations="Input validity bounds only.",
    ),
    "blood_glucose": ClinicalParameterSpec(
        observation_type="blood_glucose",
        label="Blood Glucose",
        description="Blood glucose concentration.",
        category="Metabolic Measurements",
        canonical_unit="mg/dL",
        supported_units=("mg/dL", "mmol/L"),
        conversions={
            "mg/dL": UnitConversionSpec("mg/dL", _identity, _identity, "Canonical (1:1)"),
            "mmol/L": UnitConversionSpec(
                "mmol/L",
                lambda v: v * 18.018,
                lambda v: v / 18.018,
                "1 mmol/L = 18.018 mg/dL",
            ),
        },
        display_precision=1,
        min_value=10.0,
        max_value=1500.0,
        rule_source="Clinical Chemistry plausibility bounds",
        limitations="Fasting vs random state not separated in standalone schema.",
    ),
    "hba1c": ClinicalParameterSpec(
        observation_type="hba1c",
        label="HbA1c",
        description="Glycated hemoglobin percentage (NGSP) or IFCC mmol/mol.",
        category="Metabolic Measurements",
        canonical_unit="%",
        supported_units=("%", "mmol/mol"),
        conversions={
            "%": UnitConversionSpec("%", _identity, _identity, "Canonical (1:1)"),
            "mmol/mol": UnitConversionSpec(
                "mmol/mol",
                lambda v: (0.09148 * v) + 2.152,
                lambda v: (v - 2.152) / 0.09148,
                "NGSP % = (0.09148 * IFCC mmol/mol) + 2.152",
            ),
        },
        display_precision=1,
        min_value=2.0,
        max_value=25.0,
        rule_source="IFCC-NGSP Master Equation / Clinical plausibility",
        limitations="Input validity bounds only.",
    ),
    "potassium": ClinicalParameterSpec(
        observation_type="potassium",
        label="Serum Potassium",
        description="Serum potassium electrolyte concentration.",
        category="Electrolytes",
        canonical_unit="mEq/L",
        supported_units=("mEq/L", "mmol/L"),
        conversions={
            "mEq/L": UnitConversionSpec("mEq/L", _identity, _identity, "Canonical (1:1)"),
            "mmol/L": UnitConversionSpec(
                "mmol/L", _identity, _identity, "Monovalent ion 1 mEq/L = 1 mmol/L"
            ),
        },
        display_precision=2,
        min_value=1.0,
        max_value=12.0,
        rule_source="Clinical Chemistry plausibility bounds",
        limitations="Input validity bounds only.",
    ),
    "sodium": ClinicalParameterSpec(
        observation_type="sodium",
        label="Serum Sodium",
        description="Serum sodium electrolyte concentration.",
        category="Electrolytes",
        canonical_unit="mEq/L",
        supported_units=("mEq/L", "mmol/L"),
        conversions={
            "mEq/L": UnitConversionSpec("mEq/L", _identity, _identity, "Canonical (1:1)"),
            "mmol/L": UnitConversionSpec(
                "mmol/L", _identity, _identity, "Monovalent ion 1 mEq/L = 1 mmol/L"
            ),
        },
        display_precision=1,
        min_value=80.0,
        max_value=200.0,
        rule_source="Clinical Chemistry plausibility bounds",
        limitations="Input validity bounds only.",
    ),
    "systolic_bp": ClinicalParameterSpec(
        observation_type="systolic_bp",
        label="Systolic Blood Pressure",
        description="Arterial systolic blood pressure.",
        category="Blood Pressure",
        canonical_unit="mmHg",
        supported_units=("mmHg",),
        conversions={
            "mmHg": UnitConversionSpec("mmHg", _identity, _identity, "Canonical (1:1)"),
        },
        display_precision=0,
        min_value=40.0,
        max_value=300.0,
        rule_source="ACC/AHA physiological plausibility bounds",
        limitations="Fixed mmHg unit.",
    ),
    "diastolic_bp": ClinicalParameterSpec(
        observation_type="diastolic_bp",
        label="Diastolic Blood Pressure",
        description="Arterial diastolic blood pressure.",
        category="Blood Pressure",
        canonical_unit="mmHg",
        supported_units=("mmHg",),
        conversions={
            "mmHg": UnitConversionSpec("mmHg", _identity, _identity, "Canonical (1:1)"),
        },
        display_precision=0,
        min_value=20.0,
        max_value=200.0,
        rule_source="ACC/AHA physiological plausibility bounds",
        limitations="Fixed mmHg unit.",
    ),
    "bmi": ClinicalParameterSpec(
        observation_type="bmi",
        label="Body Mass Index (BMI)",
        description="Weight-to-height squared index.",
        category="Other Clinical Parameters",
        canonical_unit="kg/m2",
        supported_units=("kg/m2",),
        conversions={
            "kg/m2": UnitConversionSpec("kg/m2", _identity, _identity, "Canonical (1:1)"),
        },
        display_precision=1,
        min_value=8.0,
        max_value=100.0,
        rule_source="Anthropometric physiological plausibility bounds",
        limitations="Fixed kg/m2 unit.",
    ),
}


def validate_and_normalize_observation(
    *,
    observation_type: str,
    numeric_value: Optional[float],
    is_missing: bool,
    raw_unit: str,
) -> tuple[Optional[float], str, Optional[float], str, str]:
    """Validate and convert an observation value into its canonical unit.

    Returns (canonical_value, canonical_unit, original_value, original_unit, rule_version).
    """
    obs_key = observation_type.strip().lower()
    if obs_key not in CLINICAL_PARAMETERS:
        raise ValueError(
            f"Unsupported observation type '{observation_type}'. Supported: {', '.join(sorted(CLINICAL_PARAMETERS))}."
        )
    spec = CLINICAL_PARAMETERS[obs_key]
    norm_unit = normalize_unit_symbol(raw_unit)
    if norm_unit not in spec.conversions:
        raise ValueError(
            f"Unsupported unit '{raw_unit}' for {obs_key}. Supported: {', '.join(spec.supported_units)}."
        )

    if is_missing:
        if numeric_value is not None:
            raise ValueError("Missing observations must not carry a numeric_value.")
        return None, spec.canonical_unit, None, norm_unit, CONVERSION_RULE_VERSION

    if numeric_value is None:
        raise ValueError("Non-missing observations must include a numeric_value.")
    if not math.isfinite(numeric_value):
        raise ValueError("Measurement value must be a finite number.")
    if numeric_value < 0:
        raise ValueError("Measurement value must be non-negative.")

    conv = spec.conversions[norm_unit]
    canonical_val = round(conv.to_canonical(float(numeric_value)), 6)
    if canonical_val < spec.min_value or canonical_val > spec.max_value:
        raise ValueError(
            f"{spec.label} value ({canonical_val:.{spec.display_precision}f} {spec.canonical_unit}) "
            f"must be between {spec.min_value} and {spec.max_value} {spec.canonical_unit}."
        )

    return (
        canonical_val,
        spec.canonical_unit,
        float(numeric_value),
        norm_unit,
        CONVERSION_RULE_VERSION,
    )
