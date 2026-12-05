FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY sandbox/common/pyproject.toml sandbox/common/
COPY sandbox/services/gateway/pyproject.toml sandbox/services/gateway/
COPY sandbox/services/orders/pyproject.toml sandbox/services/orders/
COPY sandbox/services/payments/pyproject.toml sandbox/services/payments/
COPY sandbox/loadgen/pyproject.toml sandbox/loadgen/
COPY sandbox/chaos/pyproject.toml sandbox/chaos/
RUN uv sync --frozen --no-dev --package sandbox-loadgen --no-install-workspace

COPY sandbox/loadgen sandbox/loadgen
RUN uv sync --frozen --no-dev --package sandbox-loadgen --no-editable

ENV PATH="/app/.venv/bin:$PATH"
CMD ["python", "-m", "sandbox_loadgen.main"]
