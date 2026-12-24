# Container Build and Dependency Protocol (`M1-A09-B01`, `M1-A09-B02`, `M1-A09-B06`)

- **Base Image**: `docker.io/library/python:3.11.9-slim-bookworm` pinned by immutable digest `sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317`.
- **In-Container Platform Facts**: Python `3.11.9`, Debian GNU/Linux 12 (bookworm), `glibc 2.36`, `x86_64`, pip `24.0`.
- **Wheel Tag Resolution (`B01`)**: Resolved inside disposable `python@sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317` container against Linux `manylinux` tags (`manylinux_2_17`..`manylinux_2_36`, `manylinux_2_24`, `manylinux_2_27`, `manylinux_2_28`). Direct versions match Windows lockfiles 1-for-1 (`numpy==2.4.6`, `pandas==2.3.3`, `scipy==1.17.1`, `scikit-learn==1.9.1`, `xgboost==3.2.0`, `joblib==1.6.0`, `pydantic==2.14.4`, `PyYAML==6.0.5`, `mlflow==2.22.5`, `pytest==8.4.2`).
- **Linux Lockfiles Created**:
  - `requirements-container-lock.txt`: `76` hash-pinned wheels
  - `requirements-container-dev-lock.txt`: `80` hash-pinned wheels (differs from Windows' 81 only because `colorama` is Windows-only; container also ships pre-installed `pip==24.0`, `setuptools==65.5.1`, `wheel==0.44.0`, totaling `83` distributions).
- **Windows Lockfiles Preserved**: `requirements.in`, `requirements-dev.in`, `requirements-lock.txt`, `requirements-dev-lock.txt` untouched (`M1-A09-B01`).
- **Manifest-Verified Minimal Build Context (`B06`)**: `scripts/prepare_development_build_context.py` staged `46` explicit allowlisted files into `E:\CKD_Contract_Review\stage4_2b_build_context` (zero `data/datasets/`, zero `.git/`, zero `.venv/`).
- **Built Image**: `ckd-m1-dev-runtime:stage4_2b` -> `sha256:437e508585c02a3dc080085b36794a5b408098786abc38651eb4791ed7ef2c68`, `pip check` exit code `0` (`No broken requirements found.`).
