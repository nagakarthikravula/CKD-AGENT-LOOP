from pathlib import Path
from zipfile import ZipFile
from io import BytesIO
import pandas as pd
import json

# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

RAW = ROOT / "data" / "raw"
EXTRACTED = ROOT / "data" / "extracted"
REPORTS = ROOT / "reports"

EXTRACTED.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)

# 2. Locate datasets

nhanes_zip = RAW / "ckd_ daTA.zip"
uci_zip = RAW / "chronic+kidney+disease.zip"

# 3. Store inspection results

inventory = []
column_details = []

print("=" * 60)
print("PHASE 1 - DATA COLLECTION AND INSPECTION")
print("=" * 60)

# 4. Inspect NHANES dataset

with ZipFile(nhanes_zip, "r") as archive:

    for file in archive.namelist():

        if not file.lower().endswith(".xpt"):
            continue

        name = Path(file).stem

        print(f"\nInspecting: {name}")

        raw_bytes = archive.read(file)

        df = pd.read_sas(
            BytesIO(raw_bytes),
            format="xport",
            encoding="infer"
        )

        # Save original XPT file

        destination = EXTRACTED / "nhanes"
        destination.mkdir(exist_ok=True)

        (destination / Path(file).name).write_bytes(
            raw_bytes
        )

        # Basic inspection

        rows, columns = df.shape

        duplicate_rows = int(df.duplicated().sum())

        duplicate_ids = (
            int(df["SEQN"].duplicated().sum())
            if "SEQN" in df.columns
            else None
        )

        missing_values = int(df.isna().sum().sum())

        print("Rows:", rows)
        print("Columns:", columns)
        print("Duplicate rows:", duplicate_rows)
        print("Duplicate IDs:", duplicate_ids)
        print("Missing values:", missing_values)

        inventory.append({
            "dataset": name,
            "source": "NHANES",
            "rows": rows,
            "columns": columns,
            "duplicate_rows": duplicate_rows,
            "duplicate_ids": duplicate_ids,
            "missing_values": missing_values
        })

        # Column-level inspection

        for column in df.columns:

            column_details.append({
                "dataset": name,
                "column": column,
                "data_type": str(df[column].dtype),
                "missing_count": int(
                    df[column].isna().sum()
                ),
                "missing_percentage": round(
                    df[column].isna().mean() * 100, 2
                ),
                "unique_values": int(
                    df[column].nunique()
                )
            })

# 5. Inspect UCI archive

print("\nInspecting UCI CKD archive")

with ZipFile(uci_zip, "r") as archive:

    uci_files = archive.namelist()

    destination = EXTRACTED / "uci"
    destination.mkdir(exist_ok=True)

    for file in uci_files:

        print(file)

        if not file.endswith("/"):

            (destination / Path(file).name).write_bytes(
                archive.read(file)
            )

# 6. Generate reports

inventory_df = pd.DataFrame(inventory)

inventory_df.to_csv(
    REPORTS / "01_dataset_inventory.csv",
    index=False
)

columns_df = pd.DataFrame(column_details)

columns_df.to_csv(
    REPORTS / "01_column_profile.csv",
    index=False
)

report = {
    "phase": 1,
    "nhanes_datasets": len(inventory),
    "nhanes_inspection": inventory,
    "uci_archive_contents": uci_files,
    "uci_record_inspection": "pending"
}

with open(
    REPORTS / "01_inspection_report.json", "w"
) as file:

    json.dump(report, file, indent=4)

print("\n" + "=" * 60)
print("NHANES INSPECTION COMPLETED")
print("UCI OUTER ARCHIVE INSPECTED")
print("Reports saved in:", REPORTS)
print("=" * 60)