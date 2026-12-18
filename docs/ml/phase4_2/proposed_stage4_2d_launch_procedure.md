# Proposed Stage 4.2.D Controlled Actual-Data Launch Procedure (NOT AUTHORIZED FOR STAGE B.1)

**WARNING**: Stage 4.2.D is **NOT_AUTHORIZED** and must NOT execute until Member 1 issues independent Stage 4.2.C acceptance and explicit written Stage 4.2.D authorization.

1. Require signed Stage 4.2.C acceptance and an operator-controlled Stage 4.2.D execution approval record binding immutable image ID, `runtime_policy_sha256`, `build_context_manifest_sha256`, dependency lockfiles, and expected `train.csv` SHA-256 (`f461473d00e445685f4ed1f90346feb860cfb2a73f41bf1be2ba453eb546a66b`).
2. Validate original path ancestors pre-resolution and post-resolution, reject hard-link aliases (`st_nlink > 1`), reparse points, junctions, and alternate data streams, and mount **ONLY** single file `E:\CKD_AGENT_LOOP\data\datasets\train.csv` read-only at fixed container path `/workspace/input/train.csv`.
3. Enforce host `docker create` -> `docker inspect` complete config/Env/Cmd/WorkingDir/Tmpfs/SecurityOpt/mount-translation verification -> `docker start -a` under bounded streaming collection, monotonic timeout (`120s`), and strict exit-code `0` verification.
4. Compute and verify V2 `canonical_dataset_fingerprint` inside the restricted container, validate recursive output schema, emit strictly non-patient aggregate output, and verify single-container cleanup.
