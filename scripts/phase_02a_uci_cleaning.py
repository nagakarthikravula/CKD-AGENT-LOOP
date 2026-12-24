from pathlib import Path
import pandas as pd
import csv
import re
import json

# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

FILE = (
    ROOT / "data" / "extracted" / "uci"
    / "chronic_kidney_disease_full.arff"
)

OUTPUT = ROOT / "outputs" / "phase_02"
REPORTS = ROOT / "reports"

OUTPUT.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)

attributes = []
records = []
repairs = []
rejected = []

data_section = False

print("=" * 60)
print("PHASE 2A - UCI DATA CLEANING")
print("=" * 60)

# 2. Read ARFF dataset

with open(FILE, encoding="utf-8-sig") as file:

    for line_number, line in enumerate(file, 1):

        line = line.strip()

        if not line or line.startswith("%"):
            continue

        if line.lower().startswith("@attribute"):

            match = re.match(
                r"""@attribute\s+(?:'([^']+)'|"([^"]+)"|(\S+))\s+(.+)""",
                line,
                re.IGNORECASE
            )

            if match:
                name = next(
                    x for x in match.groups()[:3]
                    if x is not None
                )

                attributes.append(name)

        elif line.lower() == "@data":

            data_section = True

        elif data_section:

            row = next(csv.reader([line]))

            row = [value.strip() for value in row]

            original_row = row.copy()

            repair_type = None

            # 3. Repair trailing empty field

            if (
                len(row) == 26
                and row[-1] == ""
                and row[-2] in ["ckd", "notckd"]
            ):

                row = row[:-1]

                repair_type = "Removed trailing empty field"

            # 4. Repair known extra middle field

            elif (
                len(row) == 26
                and line_number == 515
                and row[19] == ""
            ):

                candidate = row[:19] + row[20:]

                if candidate[18:] == [
                    "no", "no", "no",
                    "good", "no", "no", "notckd"
                ]:

                    row = candidate

                    repair_type = (
                        "Removed extra empty field "
                        "using categorical schema"
                    )

            # Record repairs

            if repair_type:

                repairs.append({
                    "line_number": line_number,
                    "repair_type": repair_type,
                    "original_record": ",".join(original_row),
                    "repaired_record": ",".join(row)
                })

            # Reject unresolved malformed rows

            if len(row) != len(attributes):

                rejected.append({
                    "line_number": line_number,
                    "raw_record": line
                })

                continue

            records.append(row)

# 5. Create DataFrame

df = pd.DataFrame(records, columns=attributes)

print("\nRecords loaded:", len(df))
print("Records repaired:", len(repairs))
print("Records rejected:", len(rejected))

# 6. Standardize missing values

for column in df.columns:

    df[column] = df[column].str.strip()

df = df.replace(["?", ""], pd.NA)

# 7. Convert numerical features

numeric_columns = [
    "age", "bp", "sg", "al", "su",
    "bgr", "bu", "sc", "sod", "pot",
    "hemo", "pcv", "wbcc", "rbcc"
]

conversion_issues = {}

for column in numeric_columns:

    before = int(df[column].isna().sum())

    df[column] = pd.to_numeric(
        df[column],
        errors="coerce"
    )

    after = int(df[column].isna().sum())

    conversion_issues[column] = after - before

# 8. Normalize categorical features

category_rules = {
    "rbc": ["normal", "abnormal"],
    "pc": ["normal", "abnormal"],
    "pcc": ["present", "notpresent"],
    "ba": ["present", "notpresent"],
    "htn": ["yes", "no"],
    "dm": ["yes", "no"],
    "cad": ["yes", "no"],
    "appet": ["good", "poor"],
    "pe": ["yes", "no"],
    "ane": ["yes", "no"],
    "class": ["ckd", "notckd"]
}

invalid_categories = {}

for column, allowed in category_rules.items():

    df[column] = df[column].str.lower().str.strip()

    invalid = (
        df[column].notna()
        & ~df[column].isin(allowed)
    )

    invalid_categories[column] = int(invalid.sum())

    df.loc[invalid, column] = pd.NA

# 9. Duplicate detection

duplicate_count = int(df.duplicated().sum())

# Preserve records until duplicate identity is verified.

# 10. Encode target variable

df["ckd_label"] = df["class"].map({
    "ckd": 1,
    "notckd": 0
}).astype("Int64")

# 11. Add source information

df["data_source"] = "UCI_CKD"

df.insert(
    0,
    "patient_id",
    [f"UCI_{i:04d}" for i in range(1, len(df) + 1)]
)

# 12. Save cleaned dataset

df.to_csv(
    OUTPUT / "uci_cleaned.csv",
    index=False
)

# 13. Save repair audit

pd.DataFrame(
    repairs,
    columns=[
        "line_number",
        "repair_type",
        "original_record",
        "repaired_record"
    ]
).to_csv(
    REPORTS / "02_uci_repair_log.csv",
    index=False
)

pd.DataFrame(
    rejected,
    columns=["line_number", "raw_record"]
).to_csv(
    REPORTS / "02_uci_rejected_rows.csv",
    index=False
)

# 14. Missing values report

missing_report = pd.DataFrame({
    "feature": df.columns,
    "missing_count": df.isna().sum().values,
    "missing_percentage": (
        df.isna().mean() * 100
    ).round(2).values
})

missing_report.to_csv(
    REPORTS / "02_uci_missingness.csv",
    index=False
)

# 15. Quality report

report = {
    "raw_records": len(records) + len(rejected),
    "cleaned_records": len(df),
    "repaired_records": len(repairs),
    "rejected_records": len(rejected),
    "duplicate_rows": duplicate_count,
    "numeric_conversion_issues": conversion_issues,
    "invalid_categories": invalid_categories,
    "missing_target_values": int(
        df["ckd_label"].isna().sum()
    ),
    "class_distribution": {
        str(key): int(value)
        for key, value in
        df["class"].value_counts().items()
    }
}

with open(
    REPORTS / "02_uci_quality_report.json", "w"
) as file:

    json.dump(report, file, indent=4)

# 16. Display final results

print("\nCleaned dataset shape:", df.shape)

print("\nClass distribution:")
print(df["class"].value_counts())

print("\nNumerical conversion issues:")
print(conversion_issues)

print("\nInvalid categories:")
print(invalid_categories)

print("\nMissing target values:")
print(df["ckd_label"].isna().sum())

print("\nDuplicate rows:", duplicate_count)

print("\n" + "=" * 60)
print("PHASE 2A - CLEANING COMPLETED")
print("Dataset saved in:", OUTPUT)
print("Reports saved in:", REPORTS)
print("=" * 60)