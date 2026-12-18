# Phase 4.2 Isolated Runtime Setup Handover

## 1. Current Workstation Capability Discovery (Read-Only)

- **OS User**: `bimmer\nagak` (unrestricted workstation user; `data/datasets/` grants `Authenticated Users:(I)(M)` and `BUILTIN\Users:(I)(RX)` across `train.csv`, `validation.csv`, and `*_optional_targets.csv`).
- **Docker CLI**: `Docker version 29.9.2` installed, daemon **not running** during read-only discovery (`docker info` unreachable).
- **WSL**: `wsl --status` shows default distribution `Ubuntu` (WSL 2 configured).

## 2. Comparison of Isolation Options

- **Option A — Restricted Container Runtime (Recommended)**:
  - Mount ONLY `train.csv` read-only (`-v <isolated_staging>/train.csv:/workspace/data/datasets/train.csv:ro`), `data/schema/` `:ro`, `configs/` `:ro`, and an isolated writable `reports/` output bind; omit `validation.csv`, `*_optional_targets.csv`, and `.git`; disable Docker socket exposure; run non-root user, `--cap-drop=ALL`, `--network=none`.
- **Option B — Dedicated Least-Privilege Windows Account**:
  - Separate local runner account with read ACL strictly on `train.csv` and explicit Deny ACL on `validation.csv`, `train_optional_targets.csv`, `validation_optional_targets.csv`; requires Windows Administrator approval.
- **Option C — Isolated VM**:
  - Highest isolation overhead; manual data/report transfer needed.

## 3. Mandatory Phase 4.2 Activation Prerequisites

Implement concrete `Phase42AuthorityVerifier` binding external runtime identity/mount evidence, pass synthetic permitted & forbidden path canaries, run `verify_development_dataset.py --mode real --json`, verify exact 21,000 rows / 7,000 patients / SHA-256 `f461473d00e445685f4ed1f90346feb860cfb2a73f41bf1be2ba453eb546a66b`, compute repeated actual V2 canonical fingerprint twice, and preserve source bytes.
