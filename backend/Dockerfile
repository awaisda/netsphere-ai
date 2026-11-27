# ---- Build stage: install the app and its dependencies into /install ----
FROM python:3.12-slim AS builder

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir --upgrade pip setuptools wheel \
    && pip install --no-cache-dir --prefix=/install .

# ---- Runtime stage ----
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# curl: healthchecks; iputils-ping/traceroute: diagnostics checks.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq5 curl iputils-ping traceroute \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /install /usr/local

# Source (for alembic + `python -m app.main`); see .dockerignore.
COPY . .

RUN useradd --create-home --shell /bin/bash app \
    && mkdir -p logs uploads keys \
    && chown -R app:app /app
USER app

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
