from pathlib import Path
import argparse
import hashlib
import json
import zipfile

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"

parser = argparse.ArgumentParser()

parser.add_argument(
    "--include-synthetic",
    action="store_true",
    help="Include synthetic datasets after sharing approval"
)

parser.add_argument(
    "--include-real",
    action="store_true",
    help="Include approved real ML datasets in internal handover"
)

args = parser.parse_args()

DIST.mkdir(exist_ok=True)

# -----------------------------------------
# 1. Common documentation
# -----------------------------------------

COMMON_FILES = [
    "README.md",
    "requirements.txt",
    "docs/METHODOLOGY.md",
    "docs/ML_HANDOVER.md",
    "docs/LIMITATIONS.md",
    "docs/FEATURE_GLOSSARY.csv",
    "outputs/phase_09/ml_feature_target_schema.json"
]

# -----------------------------------------
# 2. Reviewed aggregate report candidates
# -----------------------------------------

REPORT_FILES = [
    "reports/03_split_summary.csv",
    "reports/04_complete_case_comparison.csv",
    "reports/05_copula_correlation.csv",
    "reports/06_synthetic_statistics.csv",
    "reports/07_visit_statistics.csv",
    "reports/08_numerical_quality.csv",
    "reports/08_categorical_quality.csv",
    "reports/08_correlation_quality.csv",
    "reports/08_selection_bias_comparison.csv",
    "reports/09b_class_balance_analysis.csv",
    "reports/09b_dataset_readiness.csv"
]

# -----------------------------------------
# 3. ML tasks
# -----------------------------------------

SYNTHETIC_TASKS = [
    "synthetic_baseline_screening",
    "six_month_egfr_regression",
    "six_month_marker_classification",
    "twelve_month_egfr_regression",
    "twelve_month_marker_classification",
    "twelve_month_decline_classification"
]

REFINED_TASKS = [
    "simulated_decline_5pct_12m",
    "simulated_decline_10pct_12m",
    "simulated_decline_15pct_12m",
    "simulated_decline_20pct_12m",
    "simulated_decline_20pct_24m",
    "future_egfr_change_12m"
]

SPLITS = [
    "train.csv",
    "validation.csv",
    "test.csv"
]

# -----------------------------------------
# 4. File collection
# -----------------------------------------

ml_files = set(COMMON_FILES)

# Additional ML handover metadata

ML_SUPPORT_FILES = [
    "docs/DATA_DICTIONARY.csv",
    "docs/DATASET_CATALOG.csv",
    "reports/09_ml_dataset_inventory.csv",
    "reports/09b_dataset_inventory.csv",
    "reports/09b_class_balance_analysis.csv",
    "reports/09b_dataset_readiness.csv"
]

ml_files.update(ML_SUPPORT_FILES)

virtusa_files = set(
    COMMON_FILES + REPORT_FILES
)

# Add implementation scripts

for path in (ROOT / "scripts").glob("*.py"):
    virtusa_files.add(
        path.relative_to(ROOT).as_posix()
    )

# Add automated test source code

for path in (ROOT / "tests").glob("*.py"):
    virtusa_files.add(
        path.relative_to(ROOT).as_posix()
    )

# Include synthetic datasets only when approved

if args.include_synthetic:

    ml_files.update([
        "outputs/phase_06/synthetic_baseline.csv",
        "outputs/phase_07/synthetic_longitudinal.csv",
        "outputs/phase_07/future_outcome_labels.csv",
        "outputs/phase_09/synthetic_patient_split_manifest.csv"
    ])

    for task in SYNTHETIC_TASKS:
        for split in SPLITS:
            ml_files.add(
                f"outputs/phase_09/{task}/{split}"
            )

    for task in REFINED_TASKS:
        for split in SPLITS:
            ml_files.add(
                f"outputs/phase_09b/{task}/{split}"
            )

# Real ML datasets: internal approved handover only

if args.include_real:

    for split in SPLITS:
        ml_files.add(
            f"outputs/phase_09/real_baseline_screening/{split}"
        )

# -----------------------------------------
# 5. SHA-256 checksum
# -----------------------------------------

def sha256_file(path):

    digest = hashlib.sha256()

    with path.open("rb") as file:

        for block in iter(
            lambda: file.read(1024 * 1024),
            b""
        ):
            digest.update(block)

    return digest.hexdigest()


# -----------------------------------------
# 6. Validate required files
# -----------------------------------------

def validate_files(files):

    missing = []

    for name in sorted(files):

        path = ROOT / name

        if not path.is_file():
            missing.append(name)

        elif path.stat().st_size == 0:
            missing.append(name + " (empty)")

    if missing:

        print("\nMissing or empty files:")

        for name in missing:
            print(" -", name)

        raise SystemExit(
            "Packaging stopped. Verify required files."
        )


# -----------------------------------------
# 7. Create ZIP and manifest
# -----------------------------------------

def create_package(filename, files, package_type):

    zip_path = DIST / filename

    manifest = {
        "package_type": package_type,
        "project": "CKD Agentic AI Data Engineering POC",
        "file_count": len(files),
        "files": []
    }

    with zipfile.ZipFile(
        zip_path,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=6
    ) as archive:

        for name in sorted(files):

            path = ROOT / name

            archive.write(
                path,
                arcname=name
            )

            manifest["files"].append({
                "path": name,
                "size_bytes": path.stat().st_size,
                "sha256": sha256_file(path)
            })

        archive.writestr(
            "PACKAGE_MANIFEST.json",
            json.dumps(manifest, indent=4)
        )

    # Verify ZIP integrity

    with zipfile.ZipFile(zip_path, "r") as archive:

        damaged = archive.testzip()

        if damaged is not None:
            raise RuntimeError(
                f"ZIP integrity failed: {damaged}"
            )

    print("\nPackage created:", filename)
    print("Source files:", len(files))
    print(
        "Size:",
        round(zip_path.stat().st_size / (1024 ** 2), 2),
        "MB"
    )
    print("ZIP integrity: PASSED")
    print("SHA-256:", sha256_file(zip_path))

    return zip_path


# -----------------------------------------
# 8. Main execution
# -----------------------------------------

print("=" * 60)
print("CKD DATA ENGINEERING POC - FINAL PACKAGING")
print("=" * 60)

print("Synthetic data included:", args.include_synthetic)
print("Real ML data included:", args.include_real)

validate_files(ml_files)
validate_files(virtusa_files)

create_package(
    "CKD_ML_Team_Handover.zip",
    ml_files,
    "Internal ML Handover"
)

create_package(
    "CKD_Virtusa_POC_Submission.zip",
    virtusa_files,
    "External POC Review Candidate"
)

print("\n" + "=" * 60)
print("PACKAGING COMPLETED")
print("Output directory:", DIST)
print("Review package contents before sharing.")
print("=" * 60)