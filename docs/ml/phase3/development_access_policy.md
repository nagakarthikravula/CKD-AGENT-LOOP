# Phase 3 Development Access Policy & Residual Limitations

> **Critical Principle**: Configuration-level path validation is **application-level defense in depth**, NOT an operating-system security boundary.

---

## 1. Authorized Development Scope

- **Sole Permitted Scope**: `DEVELOPMENT_TRAINING` (identifying the intended future development track; does **not** authorize training execution in Phase 3).
- **Sole Authorized Dataset Path**: `data/datasets/train.csv` (verified V2 development partition; SHA-256 `f461473d00e445685f4ed1f90346feb860cfb2a73f41bf1be2ba453eb546a66b`).
- **Prohibited Paths**:
  - `data/datasets/validation.csv`
  - `data/datasets/train_optional_targets.csv`
  - `data/datasets/validation_optional_targets.csv`
  - Any restricted, final evaluation, Judge, or arbitrary CSV override path.

---

## 2. Path Policy Enforcement (`ml/config/path_policy.py`)

`resolve_development_dataset_path()`, `resolve_artifact_root_path()`, and `validate_authorized_relative_subpath()` enforce:

- **Dataset Path Policy**: Binds development dataset access exclusively to `data/datasets/train.csv`.
- **Artifact Root Policy (`M1-P3-003`)**: Binds `artifacts.local_root` exclusively to the `artifacts` namespace (`artifacts` or `artifacts/<subpath>`) and explicitly rejects ancestor/equal/descendant overlap with protected namespaces (`data`, `data/datasets`, `data/schema`, `data/reports`, `restricted`, `final_test`, `ml`, `tests`, `docs`, `scripts`, `reports`, `configs`, `shared`, `mlruns`, `.git`, `.venv`).

All path resolvers reject:

1. Arbitrary dataset filename overrides outside `data/datasets/train.csv`.
2. Parent-directory traversal (`..`), empty segments, `.` segments, and mixed/backslash separators.
3. Absolute path injection, POSIX rooted paths, Windows drive prefixes (`C:\...`), and drive-relative paths (`C:data/...`).
4. UNC network paths (`\\server\share\...`, `//server/share/...`) and Windows device paths (`\\?\...`).
5. NTFS Alternate Data Stream syntax (`:`) and null/control characters (`\x00`..`\x1f`, `\x7f`).
6. Windows reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1..9`, `LPT1..9`) and trailing `.` or space.
7. Symlinks and Windows NTFS directory junctions / reparse points (`FILE_ATTRIBUTE_REPARSE_POINT`) along the ancestor chain.
8. Root-prefix confusion escapes (`../proj_evil/...`) via `Path.resolve()` + `Path.relative_to(resolved_root)`.
9. Case-insensitive filename collisions on case-insensitive filesystems (NTFS).

---

## 3. Explicitly Documented Residual Limitations (`M1-P2D-005`)

Configuration validation **cannot** establish independently enforced OS or runtime authorization:

1. **Same-User OS Colocation**: `train.csv`, `validation.csv`, `train_optional_targets.csv`, and `validation_optional_targets.csv` reside in the same NTFS directory (`E:\CKD_AGENT_LOOP\data\datasets\`) under the same Windows user account.
2. **Time-of-Check to Time-of-Use (TOCTOU) Races**: Checking path containment during configuration load does not prevent external filesystem changes before a future Phase 4 `open()`.
3. **Hard-Link Identity**: NTFS hard links share an inode without triggering symlink/reparse-point attributes.
4. **Filesystems Permissions**: No OS ACL separation exists between development and validation files locally.
5. **Runtime Authorization**: `TrainingRuntimeContext` (Phase 8) must obtain trusted execution context, `operation_scope`, and `approved_dataset_fingerprint` independently of YAML configuration or Agent request assertions.

---

## 4. Phase 3 Data-Access Compliance

- Phase 3 configuration loading and `scripts/verify_ml_environment.py` do **not** open or parse `train.csv` or any prohibited CSV file.
- All path-policy rejections are verified using synthetic temporary directories (`tmp_path`) without opening real validation or optional-target files.
