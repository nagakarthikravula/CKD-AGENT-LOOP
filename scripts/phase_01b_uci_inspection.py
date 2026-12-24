from pathlib import Path
import pandas as pd
import json
import csv
import re

# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

UCI = ROOT / "data" / "extracted" / "uci"
REPORTS = ROOT / "reports"

REPORTS.mkdir(parents=True, exist_ok=True)

FILE = UCI / "chronic_kidney_disease_full.arff"

# 2. Initialize variables

attributes = []
records = []
malformed_rows = []

data_section = False

print("=" * 60)
print("PHASE 1B - UCI CKD DATA INSPECTION")
print("=" * 60)

# 3. Read ARFF file

with open(FILE, "r", encoding="utf-8-sig",
          errors="replace") as file:

    for line_number, line in enumerate(file, 1):

        line = line.strip()

        if not line or line.startswith("%"):
            continue

        # Extract attribute names

        if line.lower().startswith("@attribute"):

            match = re.match(
                r"""@attribute\s+(?:'([^']+)'|"([^"]+)"|(\S+))\s+(.+)""",
                line,
                re.IGNORECASE
            )

            if match:
                name = next(
                    value for value in match.groups()[:3]
                    if value is not None
                )

                attributes.append(name)

        elif line.lower() == "@data":

            data_section = True

        elif data_section:

            row = next(csv.reader([line]))

            row = [value.strip() for value in row]

            # Check number of attributes

            if len(row) != len(attributes):

                malformed_rows.append({
                    "line_number": line_number,
                    "expected_columns": len(attributes),
                    "actual_columns": len(row),
                    "raw_record": line
                })

                continue

            records.append(row)

# 4. Create DataFrame

df = pd.DataFrame(records, columns=attributes)

# Identify missing value markers

df = df.replace(
    ["?", "", "\t?"],
    pd.NA
)

# 5. Dataset inspection

print("\nValid records:", len(df))
print("Total columns:", len(df.columns))
print("Malformed records:", len(malformed_rows))
print("Duplicate rows:", df.duplicated().sum())
print("Missing values:", df.isna().sum().sum())

print("\nColumn names:")
print(df.columns.tolist())

print("\nFirst five records:")
print(df.head())

# 6. Column profiling

profile = pd.DataFrame({
    "column": df.columns,
    "parsed_data_type": df.dtypes.astype(str).values,
    "missing_count": df.isna().sum().values,
    "missing_percentage": (
        df.isna().mean() * 100
    ).round(2).values,
    "unique_values": df.nunique().values
})

print("\nColumn profile:")
print(profile.to_string(index=False))

# 7. Class distribution

class_distribution = {}

target_column = next(
    (
        col for col in ["class", "classification"]
        if col in df.columns
    ),
    None
)

if target_column is not None:

    print("\nTarget column:", target_column)

    print("\nCKD class distribution:")

    counts = df[target_column].value_counts(
        dropna=False
    )

    print(counts)

    class_distribution = {
        str(key): int(value)
        for key, value in counts.items()
    }

else:
    print("Warning: Target column not found")

# 8. Save reports

profile.to_csv(
    REPORTS / "01_uci_column_profile.csv",
    index=False
)

pd.DataFrame(
    malformed_rows,
    columns=[
        "line_number",
        "expected_columns",
        "actual_columns",
        "raw_record"
    ]
).to_csv(
    REPORTS / "01_uci_malformed_rows.csv",
    index=False
)

report = {
    "dataset": FILE.name,
    "total_raw_records": len(df) + len(malformed_rows),
    "valid_records": len(df),
    "columns": len(df.columns),
    "malformed_records": len(malformed_rows),
    "duplicate_rows": int(df.duplicated().sum()),
    "missing_values": int(df.isna().sum().sum()),
    "class_distribution": class_distribution
}

with open(
    REPORTS / "01_uci_inspection.json",
    "w"
) as file:

    json.dump(report, file, indent=4)

print("\n" + "=" * 60)
print("UCI CKD INSPECTION COMPLETED")
print("Reports saved in:", REPORTS)
print("=" * 60)