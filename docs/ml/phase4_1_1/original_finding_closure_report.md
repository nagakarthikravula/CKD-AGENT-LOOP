# Original Finding Closure Report (`M1-P4-002` through `M1-P4-010`)

| Finding | Parent | Original V1/V2 Issue | V3 Disposition | Verification Suite |
|---|---|---|---|---|
| `M1-P4-001` | — | Shared OS user `bimmer\nagak` & folder layout lack OS isolation | **`OPEN`** (`DEFERRED_TO_PHASE_4_2`) | `verify_development_dataset.py --mode real` (exit 1) |
| `M1-P4-002` | — | Ordinary directories misclassified as OS-isolated | **`VERIFIED_CORRECTED`** | `tests/test_phase4_1_isolation_verification.py` & `B01` |
| `M1-P4-003` | — | Public synthetic loader accepted arbitrary filesystem roots/checksums | **`VERIFIED_CORRECTED`** | `tests/test_phase4_1_synthetic_boundary.py` & `B06`/`B07` |
| `M1-P4-004` | — | Caller-constructed `DevelopmentAccessContext` could trigger real read | **`VERIFIED_CORRECTED`** | `tests/test_phase4_1_authority_boundary.py` + `M1-P4-008` closure |
| `M1-P4-005` | — | Static `_validated_construction_token` & unvalidated direct context | **`VERIFIED_CORRECTED`** | `tests/test_phase4_1_context_integrity.py` + `M1-P4-009` closure |
| `M1-P4-006` | — | Raw values & chained exceptions leaked in errors/CLI | **`VERIFIED_CORRECTED`** | `tests/test_phase4_1_error_sanitization.py` & `B18` |
| `M1-P4-007` | — | Numeric overflow / >4300-digit / Unicode conversion failures | **`VERIFIED_CORRECTED`** | `tests/test_phase4_1_numeric_boundaries.py` + `M1-P4-010` closure |
| `M1-P4-008` | `M1-P4-004` | Direct `_read_regular_file_snapshot_checked` opened files with forged `OSIsolationStatus` | **`VERIFIED_CORRECTED`** | `tests/test_phase4_1_1_boundary_corrections.py` (`test_m1_p4_008_*`) |
| `M1-P4-009` | `M1-P4-005` | Direct `DatasetContext` accepted forged `ACTUAL_V2_DEVELOPMENT` on 21k synthetic rows + SHA | **`VERIFIED_CORRECTED`** | `tests/test_phase4_1_1_boundary_corrections.py` (`test_m1_p4_009_*`) |
| `M1-P4-010` | `M1-P4-007` | Unguarded `float(v)` inside `DatasetContext.verify_integrity` raised `OverflowError` on `10**10000` | **`VERIFIED_CORRECTED`** | `tests/test_phase4_1_1_boundary_corrections.py` (`test_m1_p4_010_*`) |

Note: `M1-P2D-005` remains **`PARTIALLY_CORRECTED`** (not closed until `M1-P4-001` OS isolation in Phase 4.2 and Phase 8 trusted runtime are implemented).
