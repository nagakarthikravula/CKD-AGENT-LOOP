# DatasetContext Provenance Correction (`M1-P4-009`)

## Original V2 Behavior

In V2, `DatasetContext` accepted `access_mode="AUTHORIZED_V2_DEVELOPMENT"`, `source_category="ACTUAL_V2_DEVELOPMENT"`, `actual_release_verification="VERIFIED"`, `actual_data_authorization="ESTABLISHED"`, and `production_lineage_eligible=True` whenever supplied with `21,000` structurally valid synthetic rows (`7,000` patients, `5,305`/`15,695` targets), `EXPECTED_RAW_TRAIN_SHA256`, and a matching `DatasetValidationReport`.

## Corrected V3 Behavior

- Throughout Phase 4.1.1 (`ml/data_context.py`, `ml/data_validator.py`), **every** construction and validation pathway unconditionally enforces:
  - `access_mode == "SYNTHETIC_FIXTURE"`
  - `source_category == "SYNTHETIC_FIXTURE"`
  - `actual_release_verification == "NOT_APPLICABLE"`
  - `actual_data_authorization == "NOT_ESTABLISHED"`
  - `production_lineage_eligible is False`
  - `actual_v2_fingerprint_status == "NOT_ESTABLISHED"`
  - `release_verification_enforced is False` and `release_verification_passed is False`
- Neither matching raw SHA-256 (`EXPECTED_RAW_TRAIN_SHA256`) nor exact release dimensions (`21,000` rows / `7,000` patients) nor matching canonical digests can assert actual V2 provenance prior to Phase 4.2.
