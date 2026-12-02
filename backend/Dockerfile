# syntax=docker/dockerfile:1.7
# SecureRAG Enterprise backend — FastAPI + pgvector client + local embeddings.
# The image runs as a non-root user and never bakes secrets into layers.
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/home/app/.cache/huggingface \
    SENTENCE_TRANSFORMERS_HOME=/home/app/.cache/sentence-transformers

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl libpq5 \
    && rm -rf /var/lib/apt/lists/*

# CPU-only torch first so pip does not resolve the CUDA wheel (multi-GB).
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.15.0

COPY pyproject.toml ./
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
COPY scripts ./scripts

RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu ".[embeddings]"

RUN useradd --create-home --uid 10001 app \
    && mkdir -p /home/app/.cache /app/data/storage \
    && chown -R app:app /app /home/app/.cache

USER app

EXPOSE 8000

HEALTHCHECK --interval=20s --timeout=5s --start-period=30s --retries=5 \
    CMD curl -fsS http://127.0.0.1:8000/api/v1/health || exit 1

# Migrations and the restricted-role bootstrap are idempotent, so restarting a
# container is safe. They run with the schema-owner URL, never the runtime role.
CMD ["sh", "-c", "alembic upgrade head && python -m scripts.bootstrap_db_role && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
