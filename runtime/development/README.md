# Member 1 Restricted Development Container Runtime (`Stage 4.2.B`)

- **Base Image**: `python@sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317` (`python:3.11.9-slim-bookworm`, `linux/amd64`)
- **Stage B Scope**: Restricted non-root (`10001:10001`), read-only rootfs, network-disabled (`none`), capability-dropped (`ALL`), no-new-privileges synthetic container verification.
- **Stage B Prohibition**: Actual `data/datasets/train.csv`, `validation.csv`, and `*_optional_targets.csv` are never staged, mounted, opened, or hashed during Stage 4.2.B.
- **Invocation**: Launched strictly via `scripts/launch_development_verification.py` following `create -> docker inspect -> policy match -> start -> bounded stdout collector`.
