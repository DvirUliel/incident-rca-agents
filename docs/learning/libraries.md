# Libraries

Add an entry **before** a library is added to the project.

## Template

### <name>
- **What it is:**
- **Why we use it here:**
- **Alternatives and why not:**
- **Core concepts / APIs we use:**
- **Docs:**

---

## Tooling (Phase 0)

### uv
- **What it is:** A Python package and project manager written in Rust. Handles Python versions, virtual environments, dependency resolution and running commands.
- **Why we use it here:** One tool instead of pyenv + venv + pip + pip-tools/poetry. Very fast installs. `uv.lock` pins exact versions so installs are reproducible on any machine and in CI.
- **Alternatives and why not:** pip + venv (no lockfile, manual env management), Poetry (slower, its own config format, doesn't manage Python versions). uv is becoming the industry default.
- **Core concepts / APIs we use:**
  - `pyproject.toml`: the standard file that declares the project and its dependencies
  - `uv.lock`: exact resolved versions (commit it)
  - `uv add <pkg>` / `uv add --dev <pkg>`: add runtime vs dev-only dependencies
  - `uv sync`: create `.venv` and install exactly what the lockfile says
  - `uv run <cmd>`: run a command inside the project venv without activating it
  - `.python-version`: which Python uv uses (it downloads it if missing)
- **Docs:** https://docs.astral.sh/uv/

### ruff
- **What it is:** A linter and formatter, also from Astral and written in Rust.
- **Why we use it here:** Catches real bugs (unused variables, mutable default args, bad imports) and formats code consistently, in milliseconds. One tool replaces flake8 + isort + black + pyupgrade.
- **Alternatives and why not:** black + flake8 + isort: three tools, three configs, slower.
- **Core concepts / APIs we use:** `ruff check` (lint, `--fix` to auto-fix), `ruff format`. Rule sets chosen in `pyproject.toml` under `[tool.ruff.lint] select` (E/F = basic errors, I = import sorting, B = bugbear bug patterns, UP = modern syntax, ASYNC = async pitfalls, SIM = simplifications).
- **Docs:** https://docs.astral.sh/ruff/

### mypy
- **What it is:** A static type checker for Python.
- **Why we use it here:** Our design passes typed Pydantic models between agents, tools and the API. mypy checks that every layer uses them correctly *before* running, which matters because a real LLM run is slow and costs money, so we want type bugs caught early.
- **Alternatives and why not:** pyright (also great, faster, but mypy is still the most common in job descriptions and has a Pydantic plugin).
- **Core concepts / APIs we use:** `strict = true` (requires type hints everywhere, no implicit `Any`), the `pydantic.mypy` plugin, which understands Pydantic models.
- **Docs:** https://mypy.readthedocs.io/

### pytest + pytest-asyncio
- **What it is:** pytest is Python's standard test runner. pytest-asyncio lets tests be `async def`.
- **Why we use it here:** Our API, tools and graph are async, so tests need to await them.
- **Alternatives and why not:** unittest (more boilerplate, class-based).
- **Core concepts / APIs we use:** plain `assert`, fixtures (reusable setup injected by argument name), `monkeypatch` (temporarily set env vars), `asyncio_mode = "auto"` (any `async def test_*` just works).
- **Docs:** https://docs.pytest.org/ · https://pytest-asyncio.readthedocs.io/

## Runtime (Phase 0)

### pydantic
- **What it is:** Data validation with Python type hints. You define a class with typed fields; Pydantic validates and converts input data into it.
- **Why we use it here:** It's the backbone of the project. Agent outputs (`Finding`, `Verdict`, `RCAReport`), tool results and API schemas are all Pydantic models. LangChain's structured output and FastAPI both use Pydantic directly.
- **Alternatives and why not:** dataclasses (no validation), attrs + cattrs (less ecosystem support).
- **Core concepts / APIs we use:** `BaseModel`, `Field(...)` for constraints and defaults, `SecretStr` (hides keys in logs/reprs), `model_validate`, `model_dump`.
- **Docs:** https://docs.pydantic.dev/

### pydantic-settings
- **What it is:** A Pydantic extension that loads settings from environment variables and `.env` files into a typed model.
- **Why we use it here:** All config (model names, URLs, limits, API key) lives in one validated `Settings` class. A missing or invalid value fails at startup with a clear error, not in the middle of an investigation. It also follows the 12-factor rule that config comes from the environment.
- **Alternatives and why not:** `os.getenv` everywhere (untyped, scattered, silent `None`s), python-dotenv alone (loads the file but no validation).
- **Core concepts / APIs we use:** `BaseSettings`, `SettingsConfigDict(env_file=".env")`, env var name = field name (case-insensitive), cached `get_settings()` so it's loaded once.
- **Docs:** https://docs.pydantic.dev/latest/concepts/pydantic_settings/

## Sandbox services (Phase 1)

### FastAPI
- **What it is:** An async Python web framework built on Starlette (HTTP) and Pydantic (validation).
- **Why we use it here:** The three sandbox services, and later the investigator API. Type hints define request/response schemas, async handlers suit services that mostly wait on I/O (DB, other services), and it's the most common Python API framework in job descriptions.
- **Alternatives and why not:** Flask (sync-first, no built-in validation), Django (too heavy for small services), Litestar (good, but a smaller ecosystem).
- **Core concepts / APIs we use:** `APIRouter`, path operations (`@app.post`), Pydantic request bodies, `Depends`, middleware (`@app.middleware("http")`) for request IDs, logging and metrics, `lifespan` for startup/shutdown (open/close the DB pool and HTTP client).
- **Docs:** https://fastapi.tiangolo.com/

### uvicorn
- **What it is:** An ASGI server, the process that actually listens on the port and runs the FastAPI app.
- **Why we use it here:** The standard server for FastAPI.
- **Alternatives and why not:** Hypercorn, Granian. No reason to differ from the default.
- **Core concepts / APIs we use:** `uvicorn module:app --host 0.0.0.0 --port 8000`. We turn off its access log (`--no-access-log`) because our own middleware logs requests in JSON and skips admin routes.
- **Docs:** https://www.uvicorn.org/

### httpx
- **What it is:** An HTTP client with both sync and async APIs.
- **Why we use it here:** Service-to-service calls (gateway → orders → payments), the load generator, the chaos CLI, and in Phase 2 the agent tools that query Loki/Prometheus.
- **Alternatives and why not:** requests (sync only), aiohttp (async only, clunkier API).
- **Core concepts / APIs we use:** a shared `httpx.AsyncClient` per service (reuses connections instead of opening a new one per request), per-call `timeout=`, catching `httpx.TimeoutException` to turn it into a 504.
- **Docs:** https://www.python-httpx.org/

### prometheus-client
- **What it is:** The official Python library for exposing Prometheus metrics.
- **Why we use it here:** Every service exposes request counts, latency histograms, downstream call metrics, DB pool stats and `build_info` (current version) at `/metrics`.
- **Alternatives and why not:** OpenTelemetry metrics SDK (more general, more setup; it fits better when we add traces later).
- **Core concepts / APIs we use:**
  - `Counter`: only goes up (requests, errors). Queried with `rate()`.
  - `Histogram`: puts observations into buckets (latency). Queried with `histogram_quantile()` for p95/p99.
  - `Gauge`: goes up and down (pool connections in use, version info).
  - Labels (`service`, `route`, `status`). Keep the number of label values low: never put request IDs in labels.
  - `make_asgi_app()` to serve `/metrics`. Process metrics (`process_resident_memory_bytes`) come for free.
- **Docs:** https://prometheus.github.io/client_python/

### asyncpg
- **What it is:** A fast async PostgreSQL driver with a built-in connection pool.
- **Why we use it here:** `orders` owns the database. Its pool (`max_size=5`, acquire timeout) is what makes the "DB pool exhaustion" scenario real: slow queries hold connections until new requests time out waiting for one.
- **Alternatives and why not:** SQLAlchemy async (an ORM layer we don't need for one table), psycopg 3 (also good; asyncpg's pool API is simpler to explain).
- **Core concepts / APIs we use:** `asyncpg.create_pool(min_size, max_size)`, `pool.acquire(timeout=...)`, `conn.fetchrow/execute` with `$1` parameters (prevents SQL injection).
- **Docs:** https://magicstack.github.io/asyncpg/

## Observability infrastructure (Phase 1, Docker images)

### Prometheus
- **What it is:** A time-series database plus scraper. It pulls `/metrics` from targets on an interval and stores the numbers.
- **Why we use it here:** The Metrics agent queries it with PromQL over its HTTP API (`/api/v1/query_range`).
- **Core concepts:** scrape config, PromQL (`rate(http_requests_total{status=~"5.."}[1m])`), pull model (Prometheus calls the services, not the other way round).
- **Docs:** https://prometheus.io/docs/

### Loki
- **What it is:** Grafana's log database. It indexes only **labels** (`service`, `level`), not the full text, which makes it cheap. Text is searched at query time.
- **Why we use it here:** The Logs agent queries it with LogQL (`{service="payments", level="error"} |= "AttributeError"`).
- **Alternatives and why not:** Elasticsearch/OpenSearch (heavier, full-text indexing, more memory).
- **Docs:** https://grafana.com/docs/loki/latest/

### Grafana Alloy
- **What it is:** Grafana's telemetry collector (the successor to Promtail, which is deprecated).
- **Why we use it here:** Reads container logs through the Docker socket, parses our JSON to pull out `level` as a label, and pushes to Loki. Services just print to stdout and don't know Loki exists (12-factor logging).
- **Alternatives and why not:** Promtail (deprecated), Fluent Bit (fine, but Alloy fits the Grafana stack best), pushing straight from the app (couples app code to the log backend, and logs are lost if Loki is down).
- **Docs:** https://grafana.com/docs/alloy/latest/

### Grafana
- **What it is:** A dashboard UI over Prometheus and Loki.
- **Why we use it here:** For **you**, to see what the agents will see and confirm the scenarios produce real signals. Agents don't use it.
- **Docs:** https://grafana.com/docs/grafana/latest/
