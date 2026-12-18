# Phase 4 Development Access Boundary & OS Isolation Analysis

> **Key Security Finding (`M1-P4-001` / `M1-P2D-005`)**: In the current workstation environment (`bimmer\nagak`), `data/datasets/train.csv`, `data/datasets/validation.csv`, `data/datasets/train_optional_targets.csv`, and `data/datasets/validation_optional_targets.csv` reside in the same NTFS directory with inherited `NT AUTHORITY\Authenticated Users:(I)(M)` and `BUILTIN\Users:(I)(RX)` permissions. Therefore, real-data V2 execution is **withheld (`NOT_EXECUTED`)** and fails closed (`DATA_ACCESS_DENIED`).

---

## 1. Defense Layers Distinguished

1. **Configuration-Level Restrictions (`ml/config/`)**: Rejects arbitrary dataset paths and scopes outside `DEVELOPMENT_TRAINING`. Defense-in-depth only; not an OS security boundary.
2. **Application-Level Access Context (`ml/data_access.py`)**: `DevelopmentAccessContext` binds `mode`, `authority_provenance`, `operation_scope="DEVELOPMENT_TRAINING"`, `dataset_version="V2"`, `dataset_relative_path`, and `expected_raw_sha256` (unmodifiable on real V2 mode). Rejects `authorized=True`, env-var redirection, and fallback datasets.
3. **Independently Enforced OS Isolation (`verify_development_os_isolation()`, hardened in Phase 4.1)**: Non-invasively inspects `data/datasets/` presence and ACL metadata (`icacls` / POSIX mode) without opening `validation.csv`, and **always fails closed (`isolated=False`, `UNVERIFIED` / `VERIFICATION_FAILED`)** unless an independent Phase 4.2 runtime verifier is established. Empty directories or absent prohibited sibling names do **not** imply isolation.
4. **Bounded Single-Handle Snapshot Verification (`resolve_and_verify_source_snapshot()`)**: Rejects symlinks/junctions, opens one descriptor with `O_RDONLY | O_NOFOLLOW`, validates `S_ISREG` and `<= 64 MiB`, checks `fstat`/`lstat` before and after read, hashes exact bytes against `expected_raw_sha256`, and parses those exact bytes.

---

## 2. Residual Filesystem Limitations

- Between `lstat` and `os.open`, or via NTFS hard links (`st_nlink > 1`) sharing an inode, OS-level filesystem races cannot be 100% eliminated by user-space Python alone.
- `DevelopmentAccessContext` in-memory construction cannot itself provide OS-level authorization; real-data authorization requires an isolated environment.

---

## 3. Setup Recommendation to Unblock Real V2 Execution

Without altering existing protected dataset files in-place without authorization, establish one of:
1. **Isolated Development Mount / Workspace**: Mount or copy (preserving byte SHA-256 `f461473d00e445685f4ed1f90346feb860cfb2a73f41bf1be2ba453eb546a66b`) **only** `data/datasets/train.csv`, `data/schema/*`, `data/reports/*`, `data/README.md`, and `data/LIMITATIONS.md` into an isolated container/directory where `validation.csv` and `*_optional_targets.csv` do not exist.
2. **Least-Privilege Windows Account**: Run Phase 4/5/8–9 under a dedicated non-privileged local service/runner account granted read access exclusively to `train.csv` and explicit deny ACLs on `validation.csv` and `*_optional_targets.csv`.
