FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1
WORKDIR /app

# Layer 1: third-party dependencies only. Cached until uv.lock or a pyproject changes.
COPY pyproject.toml uv.lock ./
COPY sandbox/common/pyproject.toml sandbox/common/
COPY sandbox/services/gateway/pyproject.toml sandbox/services/gateway/
COPY sandbox/services/orders/pyproject.toml sandbox/services/orders/
COPY sandbox/services/payments/pyproject.toml sandbox/services/payments/
COPY sandbox/loadgen/pyproject.toml sandbox/loadgen/
COPY sandbox/chaos/pyproject.toml sandbox/chaos/
RUN uv sync --frozen --no-dev --package payments-service --no-install-workspace

# Layer 2: our code. Rebuilding after a code change only redoes this part.
COPY sandbox/common sandbox/common
COPY sandbox/services/payments sandbox/services/payments
RUN uv sync --frozen --no-dev --package payments-service --no-editable

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "payments_service.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
