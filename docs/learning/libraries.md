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
- **Why we use it here:** Service-to-service calls (gateway → orders → payments), the load generator, the chaos CLI, and the agent tools that query Loki/Prometheus (added to the investigator package in Phase 2). Tests use `httpx.MockTransport` to answer requests in-process with recorded responses.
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

---

## Agents (Phase 2)

### LangGraph (`langgraph` 1.2)
- **What it is:** A library for running LLM workflows as a graph: shared **state**, **nodes** (functions that return state updates) and **edges** (what runs next). It also handles parallel branches, loops, streaming events and checkpointing (saving state so a run can resume).
- **Why we use it here:** Our investigation is a graph: Planner → 3 workers *in parallel* → Reporter, and in Phase 3 a Judge that can loop back. LangGraph gives us parallel fan-out (`Send`), safe merging of parallel results (reducers), a loop with a hard cap, event streaming for the UI, and a Postgres checkpointer, without us writing that plumbing.
- **Alternatives and why not:** Plain `asyncio.gather` over SDK calls (fine for one fan-out, but loops, resumable state and streaming become hand-written plumbing); CrewAI / AutoGen (higher-level "agent teams" that hide control flow; we want explicit, testable routing); Anthropic Managed Agents (hosted loop; great for production agents, but here the point is to show we can design and test the orchestration ourselves).
- **Core concepts / APIs we use:**
  - `StateGraph(InvestigationState)`, `add_node`, `add_edge`, `START`/`END`, `compile()`
  - `Send("worker", payload)`: start one node run per payload, all in parallel (fan-out)
  - `Annotated[list[Finding], operator.add]`: a **reducer**, so parallel workers' results are appended, not overwritten
  - `add_node(..., input_schema=WorkerInput)`: a node that receives its own small input instead of the whole state
  - `get_stream_writer()` + `astream(stream_mode=["updates", "custom"])`: live events (tool calls, node finished) for the CLI now and SSE later
- **Docs:** https://docs.langchain.com/oss/python/langgraph/overview

### langchain-anthropic (`langchain-anthropic` 1.9, brings `langchain-core`)
- **What it is:** LangChain's Claude chat model (`ChatAnthropic`) on top of the official `anthropic` SDK, using LangChain's standard message types (`SystemMessage`, `HumanMessage`, `AIMessage`, `ToolMessage`).
- **Why we use it here:** LangGraph nodes and LangChain chat models share one message format, and `ChatAnthropic` gives us tool calling (`bind_tools`), structured output, token usage (`usage_metadata`) and retries. The standard `BaseChatModel` interface also means tests can swap in a scripted fake model.
- **Alternatives and why not:** The raw `anthropic` SDK (fully fine and more direct; we'd write message conversion, tool-call parsing and the fake model interface ourselves). Using it would be a reasonable choice; we pick the LangChain model because it's what LangGraph is built around.
- **Core concepts / APIs we use:**
  - `ChatAnthropic(model=..., effort=..., max_retries=...)`: `effort` sets `output_config.effort` (how much the model thinks)
  - `bind_tools([...])`: tells the model which tools exist; tool calls come back on `AIMessage.tool_calls`
  - `with_structured_output(Model, method="json_schema", include_raw=True)`: Claude's native structured outputs, returns a validated Pydantic object plus the raw message (for token usage). **Not** the default `function_calling` method: it forces a tool call, which Sonnet 5.5 rejects with a 400.
  - `AIMessage.usage_metadata`: input/output tokens, used to print the cost of each run
- **Docs:** https://docs.langchain.com/oss/python/integrations/chat/anthropic

## API (Phase 4)

### FastAPI + uvicorn (now also in the investigator)
- Already described under Sandbox services. The investigator API uses the same two, plus FastAPI's built-in Server-Sent Events support (`fastapi.sse.EventSourceResponse`, `ServerSentEvent`, added in recent FastAPI versions), so no separate SSE library is needed.
- **Why not `sse-starlette`:** it was the standard choice before FastAPI had SSE built in. One less dependency now.
- **Core concepts / APIs we use:** an `async` generator that yields `ServerSentEvent(id=..., event=..., data=...)`, returned through `response_class=EventSourceResponse`; the `Last-Event-ID` request header for resuming; keep-alive comments so proxies don't close an idle stream; `lifespan` to open and close the DB pool and resume interrupted runs.
- **Docs:** https://fastapi.tiangolo.com/tutorial/server-sent-events/

### psycopg 3 (`psycopg[binary,pool]`)
- **What it is:** The modern PostgreSQL driver for Python, with sync and async APIs. `psycopg_pool` adds connection pools.
- **Why we use it here:** The LangGraph Postgres checkpointer is built on it, so using it for our own tables too means one driver and one connection pool in the investigator. `binary` ships the C speedups as a wheel (no compiler needed).
- **Alternatives and why not:** asyncpg (used in the sandbox's `orders`; slightly faster, but the checkpointer doesn't support it, so we'd run two drivers and two pools), SQLAlchemy (an ORM layer we don't need for two tables).
- **Core concepts / APIs we use:** `AsyncConnectionPool(conninfo, open=False)` then `await pool.open()`; `async with pool.connection() as conn`; `%s` placeholders (parameters are sent separately, so no SQL injection); `psycopg.types.json.Jsonb` for JSONB columns; `row_factory=dict_row`; `conn.transaction()`.
- **Docs:** https://www.psycopg.org/psycopg3/docs/

### langgraph-checkpoint-postgres
- **What it is:** LangGraph's checkpointer that saves graph state to Postgres.
- **Why we use it here:** After every superstep (planner, the parallel workers, judge, reporter) the state is saved under the investigation's `thread_id`. If the API process dies, the run resumes from the last checkpoint instead of starting over, and workers that had already finished in the interrupted step are not run (or paid for) again.
- **Alternatives and why not:** `InMemorySaver` (lost on restart, fine for tests), SQLite saver (we already run Postgres), our own snapshots (re-implementing what LangGraph does, worse).
- **Core concepts / APIs we use:** `AsyncPostgresSaver(pool)`, `await saver.setup()` (creates its tables, safe to call every start), `graph.compile(checkpointer=saver)`, `config={"configurable": {"thread_id": id}}`, resuming with `graph.astream(None, config)`. It serializes state with its own serializer, so our Pydantic models and datetimes in the state survive the round trip.
- **Docs:** https://langchain-ai.github.io/langgraph/concepts/persistence/

## UI (Phase 5)

### Vite
- **What it is:** A frontend dev server and build tool. In development it serves source files as native ES modules with instant hot reload; `vite build` bundles the app for production.
- **Why we use it here:** The plan's UI stack. It's the standard way to start a React app now (Create React App is deprecated), and its dev-server proxy lets the UI call both APIs on one origin, so neither API needs CORS settings.
- **Alternatives and why not:** Next.js (server rendering and routing we don't need for one page that talks to our own API), Create React App (deprecated), plain esbuild (we'd write the dev server ourselves).
- **Core concepts / APIs we use:** `vite.config.ts`, `server.proxy` (`/api` → the investigator on :8000, `/lab` → the lab API on :8090), `import.meta.env`, `vite build`.
- **Docs:** https://vite.dev/guide/

### React + TypeScript
- **What it is:** React renders the UI from state; TypeScript adds static types to JavaScript.
- **Why we use it here:** React is in the plan and already familiar. TypeScript keeps the API contract typed on the frontend too, so a renamed backend field is a compile error, not a blank box in the demo.
- **Alternatives and why not:** Plain JavaScript (no checked API contract), Svelte/Vue (fine, but the plan and my experience are React).
- **Version note:** TypeScript is pinned to 5.9. The Vite template now ships TypeScript 7 (the native compiler), but `openapi-typescript` still needs TypeScript 5's compiler API (D40).
- **Core concepts / APIs we use:** function components, `useState`/`useReducer` for the timeline, `useEffect` with a cleanup function to open and close the event stream, custom hooks. No Redux or router: one page, local state.
- **Docs:** https://react.dev/learn, https://www.typescriptlang.org/docs/

### Tailwind CSS (v4, `@tailwindcss/vite`)
- **What it is:** Utility classes (`flex`, `gap-2`, `text-sm`) applied directly in markup instead of separate CSS files.
- **Why we use it here:** In the plan. Fast to build a clean three-column layout without a component library, and v4 needs no config file: one `@import "tailwindcss"` and the Vite plugin.
- **Alternatives and why not:** A component library like MUI (heavy, and the look is generic), CSS modules (more files for a small UI).
- **Core concepts / APIs we use:** utility classes, responsive prefixes (`lg:`), `@theme` for a couple of custom colours.
- **Docs:** https://tailwindcss.com/docs

### openapi-typescript
- **What it is:** Generates TypeScript types from an OpenAPI schema.
- **Why we use it here:** FastAPI already produces an OpenAPI schema from our Pydantic models. Generating the TS types from it means `schemas.py` is the single source of truth, and a CI step fails if the committed types are stale.
- **Alternatives and why not:** Hand-written interfaces (drift silently), a full generated client like orval (more code than three `fetch` calls need).
- **Core concepts / APIs we use:** `openapi-typescript schema.json -o schema.ts`, then `components["schemas"]["InvestigationDetail"]`.
- **Docs:** https://openapi-ts.dev/

### Vitest + Testing Library (+ jsdom)
- **What it is:** Vitest is a test runner that reuses Vite's config; Testing Library renders components and finds elements the way a user would (by role and text); jsdom is a browser DOM in Node.
- **Why we use it here:** Component and hook tests (timeline grouping, report rendering, the event-stream hook with a fake `EventSource`) without a real browser or backend.
- **Alternatives and why not:** Jest (needs separate TS/ESM setup that Vitest gets from Vite), Playwright end-to-end tests (valuable later, but slow and needs the whole stack; out of scope now).
- **Core concepts / APIs we use:** `describe`/`it`/`expect`, `vi.fn()`/`vi.stubGlobal`, `render`, `screen.getByRole`, `userEvent.click`, `@testing-library/jest-dom` matchers like `toBeInTheDocument`.
- **Docs:** https://vitest.dev/guide/, https://testing-library.com/docs/react-testing-library/intro/

### oxlint
- **What it is:** A JavaScript/TypeScript linter written in Rust, the UI's equivalent of ruff (and like ruff, many times faster than the tool it replaces).
- **Why we use it here:** The current Vite React template ships it, and it has the React hooks rules that matter: `rules-of-hooks` and `exhaustive-deps` (missing effect dependencies, the classic source of stale-state bugs). CI runs it on every PR.
- **Alternatives and why not:** ESLint with typescript-eslint (the long-time standard with the biggest plugin ecosystem, but slower and more config; nothing we need is missing from oxlint), Biome (lint and format in one, but weaker React hooks rules).
- **Docs:** https://oxc.rs/docs/guide/usage/linter

### GitHub Actions
- **What it is:** GitHub's CI. A YAML workflow runs jobs on every push or pull request.
- **Why we use it here:** From Phase 5 every change goes through a PR, and the PR shows whether lint, types, fast tests and the UI build pass before it's merged.
- **Docs:** https://docs.github.com/en/actions

## Observability (Phase 6)

### Langfuse (Python SDK v5, Langfuse Cloud free tier)
- **What it is:** an open-source tracing and analytics tool for LLM apps. It records each run as a tree of steps (graph nodes, model calls, tool calls) with input, output, tokens, cost and latency.
- **Problem it solves here:** our own `usage` records only totals per agent. Langfuse shows the inside of one investigation: the exact prompt each agent got, its answer, each tool call and where the time went. That's what you need to debug a wrong RCA or a slow run.
- **Alternatives:** LangSmith (LangChain's own, closed source; similar features); OpenTelemetry + Jaeger (generic traces, no LLM view of prompts, tokens and cost; kept for "later" in PLAN.md); only our own logs (no per-call view).
- **Why Langfuse:** open source and self-hostable if a company needs that, free cloud tier, and a LangChain callback that works with LangGraph without changing agent code.
- **Core concepts we use:**
  - `Langfuse(public_key=..., secret_key=..., base_url=...)`: the client. It sends in the background (OpenTelemetry under the hood), so it doesn't slow the run.
  - `langfuse.langchain.CallbackHandler`: a LangChain callback. Passed as `config={"callbacks": [handler]}` to `graph.astream`, it reports every node, model call and tool in the graph.
  - Trace attributes from the run config's metadata: `langfuse_session_id` (we use the investigation id, so a resumed run joins the same session) and `langfuse_tags`.
  - `flush()` / `shutdown()`: send what's buffered before the process exits.
- **Privacy:** prompts and tool results (sandbox logs and metrics) go to Langfuse's servers. Fine for a sandbox; a real company would self-host it or mask inputs (`mask_otel_spans`).
- **Docs:** https://langfuse.com/docs/integrations/langchain/tracing
