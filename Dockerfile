FROM node:24-bookworm-slim@sha256:0e0ff40c39bc087845bfb27465a0df4ea419520094bc35842ff83dd8cbe6f9b6 AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm@sha256:392307d22300de8b5986851a12d9176dfc0fc073e65bf6523ebd7dcbeb23564e AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY backend/requirements-build.lock backend/requirements.lock ./
RUN pip install --require-hashes -r requirements-build.lock
COPY backend/pyproject.toml ./
COPY backend/src ./src
RUN pip wheel --no-deps --no-build-isolation --wheel-dir /wheels . \
    && python -m venv /opt/venv \
    && /opt/venv/bin/pip install --require-hashes -r requirements.lock \
    && /opt/venv/bin/pip install --no-deps /wheels/*.whl \
    && /opt/venv/bin/pip check

FROM python:3.12-slim-bookworm@sha256:392307d22300de8b5986851a12d9176dfc0fc073e65bf6523ebd7dcbeb23564e AS runtime
ENV PATH="/opt/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --chmod=644 backend/logging.json ./logging.json
COPY --from=frontend /build/dist /app/static
ENV STATIC_DIR=/app/static
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=30s --retries=3 CMD ["python", "-c", "from urllib.request import Request, urlopen; from building_location.api.settings import Settings; urlopen(Request('http://127.0.0.1:8000/health/ready', headers={'Host': Settings.from_env().allowed_hosts[0]}), timeout=2)"]
CMD ["python", "-m", "uvicorn", "building_location.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log", "--no-proxy-headers", "--timeout-graceful-shutdown", "20", "--log-config", "/app/logging.json"]

FROM runtime AS test
USER root
COPY backend/requirements-test.lock /tmp/requirements-test.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements-test.lock && pip check
COPY backend/tests /app/backend/tests
COPY backend/scripts /app/backend/scripts
COPY contracts /app/contracts
WORKDIR /app/backend
USER 10001:10001
RUN python -W error -m unittest discover -s tests -q

FROM runtime AS final
