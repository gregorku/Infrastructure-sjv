# Local collector image. Not started by deploy.sh.
# Build context is the repository root so backend ingest sources can be copied.

ARG PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
FROM ${PYTHON_IMAGE} AS builder

COPY --from=ghcr.io/astral-sh/uv:0.9.7@sha256:ba4857bf2a068e9bc0e64eed8563b065908a4cd6bfb66b531a9c424c8e25e142 \
    /uv /usr/local/bin/uv

WORKDIR /src
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/sjv-venv \
    UV_PYTHON_DOWNLOADS=never

COPY app/backend/pyproject.toml app/backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM ${PYTHON_IMAGE}

COPY --from=builder /opt/sjv-venv /opt/sjv-venv
COPY app/backend/sjv_ingest /app/sjv_ingest
COPY app/backend/sjv_collector /app/sjv_collector

ENV PATH="/opt/sjv-venv/bin:${PATH}" \
    PYTHONPATH=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MQTT_HOST=sjv-mosquitto \
    MQTT_PORT=1883 \
    COLLECTOR_HEARTBEAT_PATH=/tmp/sjv-collector.heartbeat

RUN useradd --create-home --uid 10002 --shell /usr/sbin/nologin sjvcollector \
    && mkdir -p /tmp \
    && chown -R sjvcollector:sjvcollector /app /opt/sjv-venv

USER sjvcollector
WORKDIR /app
CMD ["python", "-m", "sjv_collector"]
