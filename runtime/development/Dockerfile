FROM python@sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONNOUSERSITE=1 \
    PYTHONHASHSEED=0

RUN groupadd --gid 10001 ckd_worker \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin ckd_worker \
    && mkdir -p /app /workspace/input /workspace/data/schema /workspace/configs/ml \
    && chmod 0755 /app /workspace /workspace/input /workspace/data /workspace/data/schema /workspace/configs /workspace/configs/ml

WORKDIR /app

COPY requirements-container-lock.txt requirements-container-dev-lock.txt /app/
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r /app/requirements-container-dev-lock.txt \
    && python -m pip check

COPY configs /app/configs
COPY data /app/data
COPY ml /app/ml
COPY scripts /app/scripts
COPY tests /app/tests
COPY runtime /app/runtime

RUN chmod -R a=rX /app

USER 10001:10001

ENTRYPOINT ["python", "/app/scripts/verify_development_runtime.py"]
