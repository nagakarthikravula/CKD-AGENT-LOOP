# Synthetic Ingestion Boundary (`M1-P4-003`)

## Architectural Separation

1. **Pure Parsing & Validation Core**: `ml/data_loader.py::parse_verified_csv_bytes(...)` and `ml/data_validator.py::validate_parsed_dataset(...)` strictly validate bounded CSV byte payloads without filesystem privileges.
2. **Controlled Synthetic Fixture Adapter**: `ml/data_loader.py::load_synthetic_development_data(raw_bytes, *, config, ...)` operates exclusively on bounded in-memory `bytes` inside synthetic test/CLI flows.
   - The unrestricted public `build_synthetic_access_context(synthetic_root=..., relative_path=..., expected_raw_sha256=...)` API has been **removed**.
   - `load_development_data()` rejects `SYNTHETIC_FIXTURE` contexts (`DATA_ACCESS_DENIED`).
3. **Actual Development Adapter**: `ml/data_loader.py::load_development_data(...)` exclusively handles `AUTHORIZED_V2_DEVELOPMENT` and fails closed in Phase 4.1 prior to any `os.open()`.

## Non-Authoritative Synthetic Provenance

Every synthetic `DatasetContext` and `DatasetValidationReport` records:

- `source_category = "SYNTHETIC_FIXTURE"`
- `actual_release_verification = "NOT_APPLICABLE"`
- `actual_data_authorization = "NOT_ESTABLISHED"`
- `production_lineage_eligible = False`
- `actual_v2_fingerprint_status = "NOT_ESTABLISHED"`

Cross-promotion from `SYNTHETIC_FIXTURE` to `AUTHORIZED_V2_DEVELOPMENT` / `ACTUAL_V2_DEVELOPMENT` is explicitly blocked in `DatasetContext.verify_integrity()`.
