# Trusted Authority Boundary (`M1-P4-004`)

## Policy vs. Authority Separation

`DevelopmentAccessContext` carries policy metadata (`mode`, `dataset_relative_path`, `expected_raw_sha256`, `dataset_version`, `operation_scope`). Its existence **never** grants permission to open host files.

## Fail-Closed Decision Ordering

1. Validate `DevelopmentAccessContext` type, `AUTHORIZED_V2_DEVELOPMENT` mode, and `DEVELOPMENT_TRAINING` scope.
2. Execute `Phase42AuthorityVerifier.verify_isolation_and_authority(...)` (`FailClosedPhase41AuthorityVerifier` in Phase 4.1).
3. Fail closed with `DATA_ACCESS_DENIED` BEFORE resolving `data/datasets/train.csv`, reading `data/schema/*`, or calling `os.open()`.
4. (Phase 4.2 future): Only after independent isolation passes, resolve path, open single descriptor (`O_NOFOLLOW`), read bounded snapshot, verify SHA-256 against `EXPECTED_RAW_TRAIN_SHA256`, validate schemas/data, and fingerprint.

## Phase 4.2 Verifier Contract (`ml/data_access.py::Phase42AuthorityVerifier`)

- **Authority Owner**: External host/infrastructure operator.
- **No Fake Secrets**: Phase 4.1 implements no hardcoded keys, self-signed tokens, or env-var bypasses.
