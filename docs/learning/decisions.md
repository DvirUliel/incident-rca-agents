# Decision Log

Each entry: context, options, decision, why, trade-offs. Newest at the bottom.

---

## D1. Project topic: incident root-cause investigator
- **Context:** Needed a non-generic multi-agent project that shows production backend + agent skills.
- **Options:** Data investigation analyst, SEC filing analyst, security alert triage, code review pipeline, incident RCA.
- **Decision:** Incident RCA.
- **Why:** The work splits naturally into parallel tasks (logs / metrics / deploys). We inject the faults ourselves, so we know the true root cause and can **measure accuracy**. It also uses real backend infrastructure (Docker, Prometheus, Loki).
- **Trade-offs:** More setup than a pure-LLM project (we have to build the sandbox). The sandbox is simpler than real production, so results won't fully carry over to real systems.

## D2. LangGraph for orchestration
- **Context:** Need parallel fan-out, a feedback loop (Judge → Planner) and saved state.
- **Options:** Plain Anthropic SDK + asyncio, LangGraph, CrewAI, Claude Agent SDK.
- **Decision:** LangGraph.
- **Why:** The workflow is explicit as a graph (nodes + edges), so the control flow is visible and testable. The Send API handles dynamic fan-out, reducers merge parallel results, and the built-in checkpointers save state to Postgres. It's also the most common choice in AI engineering job descriptions.
- **Trade-offs:** Extra abstraction and a learning curve. Plain asyncio could do the fan-out, but we'd have to build checkpointing, loops and streaming ourselves. CrewAI is higher-level but less explicit about control flow.

## D3. Claude models, split by role
- **Decision:** Sonnet 5.5 for Planner / Judge / Reporter, Haiku 5.5 for Workers. Configurable via env.
- **Why:** The reasoning-heavy steps happen once per loop; workers make many tool calls, so a cheaper, faster model keeps cost and latency down.
- **Trade-offs:** Haiku may miss subtle signals. If evals show that, we upgrade the workers, and the eval numbers justify the choice either way.

## D4. Logs + metrics first, traces later
- **Why:** Gets to a working demo faster. Most of the scenarios can be diagnosed from logs + metrics.
- **Trade-offs:** No request-level dependency view. Cross-service correlation relies on request IDs in the logs.

## D5. One Docker image for all sandbox services (SUPERSEDED by D11)
- **Decision:** One FastAPI app; the `SERVICE_NAME` env var decides whether it acts as gateway, orders or payments.
- **Why:** One codebase, one Dockerfile, much faster to build and change.
- **Trade-offs:** Less realistic than separate codebases, but the agents can't tell the difference.

## D6. Background runs with asyncio, no Celery/Redis
- **Why:** One API process is enough at portfolio scale, so we avoid an extra broker and worker process.
- **Trade-offs:** Runs die if the API process restarts. That's partly covered by Postgres checkpointing (we can resume). At real scale we'd move to a task queue (Celery, Arq, or a durable workflow engine).

## D7. Judge verifies evidence in code before using an LLM
- **Decision:** The Judge re-runs each cited query and checks that the snippet/value exists. Only then does an LLM review the reasoning.
- **Why:** LLM judges can be fooled by confident, made-up evidence. A deterministic check catches hallucinated evidence reliably and gives a measurable "hallucinated-evidence rate".
- **Trade-offs:** Snippet matching needs some tolerance (time windows, number rounding). Wrong reasoning based on real evidence still gets through, and that's what the LLM layer is for.

## D8. Strict type checking from day one
- **Decision:** mypy `strict = true` with the Pydantic plugin.
- **Why:** Data moves between many layers (LLM output → Pydantic model → graph state → API → UI). Strict typing catches mismatches early, which matters more when a real test run is slow and costs money. Turning strict mode on later is painful, because hundreds of errors pile up.
- **Trade-offs:** Some extra annotation work, and third-party libraries without type hints sometimes need `# type: ignore` or stub packages.

## D9. Config: one typed Settings class, fail fast
- **Decision:** `investigator/config.py` with pydantic-settings, limits validated with `Field(ge=, le=)`, API key as `SecretStr`, loaded once through a cached `get_settings()`.
- **Why:** One place to see every setting. A bad value (e.g. `JUDGE_MAX_ITERATIONS=50`) crashes at startup with a clear message instead of causing a runaway loop that burns money. `SecretStr` keeps the key out of logs and tracebacks.
- **Trade-offs:** `lru_cache` means settings don't change while the process is running. That's fine for us; tests build `Settings(...)` directly instead.

## D10. Sandbox Postgres on host port 55432
- **Context:** This machine already runs two native Postgres servers on 5432 and 5433.
- **Decision:** Map the container's 5432 to host port 55432. Inside the Docker network, services still use `postgres:5432`.
- **Why:** Avoids clashing with other local databases without touching them.
- **Concept:** `"HOST:CONTAINER"` in compose `ports` exposes a container port on your machine. Containers talk to each other by service name on the internal network and don't need published ports.

## D11. Separate codebase and image per service (replaces D5)
- **Context:** D5 built all three services from one codebase to save time. On review, that weakens both realism and the microservices story.
- **Decision:** `gateway`, `orders`, `payments` each get their own FastAPI app and Dockerfile under `sandbox/services/`. Code every service needs (JSON logging to Loki, Prometheus metrics, chaos flags) lives in a shared `sandbox/common/` package.
- **Why:** Each service has its own job and its own ways of failing (gateway: timeouts/routing; orders: owns the DB; payments: slow external provider). Deploy diffs touch real service-specific code, so the Deploy agent has real evidence to reason about. Independent images mean each service can be "deployed" (rebuilt/restarted) on its own, as in real microservices.
- **Trade-offs:** About half a day more work, plus three Dockerfiles to maintain. The shared `common` package couples the services a little; real companies handle this the same way with an internal library, so it's an accepted trade-off.
- **Lesson:** Speed shortcuts are fine only when they don't weaken what the project is meant to show.

## D12. uv workspace: one lockfile, one package per service
- **Decision:** The root `pyproject.toml` declares a uv workspace. `sandbox-common`, each service, `loadgen` and `chaos` are separate packages with their own dependencies; one `uv.lock` pins everything.
- **Why:** Each service declares only what it needs (only `orders` has asyncpg), and each Docker image installs only its own package (`uv sync --package orders-service`). One lockfile means every service uses the same version of shared libraries, so there's no "works in orders, breaks in payments" drift.
- **Trade-offs:** Each Dockerfile has to copy every member's `pyproject.toml` (uv needs them to read the workspace). Big monorepos often use per-service lockfiles instead, which allows independent upgrades.

## D13. Logs go to stdout; Alloy ships them to Loki
- **Decision:** Services print JSON lines to stdout. Grafana Alloy reads container logs through the Docker socket and pushes them to Loki, adding the labels `service` (from the compose service name) and `level` (parsed from the JSON).
- **Why:** 12-factor logging: the app doesn't know or care where logs go. If Loki is down, the app keeps working. This is how Kubernetes and most production setups work.
- **Trade-offs:** One more container. A startup race (containers created at the same moment as Alloy weren't discovered on first boot) is solved by starting Alloy after the sandbox services are healthy.
- **Concept, label cardinality:** Only low-variety fields (`service`, `level`) become Loki labels. `request_id` stays in the log line, because a label with millions of values would break Loki's index. Same rule for Prometheus: `route` uses the template `/orders/{order_id}`, never the real ID.

## D14. Request ID propagation for cross-service correlation
- **Decision:** The gateway creates an `X-Request-ID` (or reuses the client's). `call_downstream` forwards it, and a `ContextVar` makes the formatter add it to every log line written during that request.
- **Why:** Without traces (D4), this is how the agents connect "gateway 502" → "orders payment failed" → "payments AttributeError" for the same request.
- **Concept, ContextVar:** Like a global variable, but each async task (each request) sees its own value. Setting it in middleware makes it visible to all code that runs for that request, with no need to pass it through every function.

## D15. Faults through real mechanisms, not fake errors
- **Decision:** Chaos flags change *behaviour*, and the failure comes from real code paths: a real `AttributeError` from the 1.4.0 logic, real `pg_sleep` holding real pool connections until real acquire timeouts, real provider latency causing real httpx timeouts.
- **Why:** The evidence (tracebacks, pool metrics, timeout logs, cascading 5xx) is the same kind an on-call engineer sees. Agents can't succeed by pattern-matching on a fake "ERROR: injected fault" line. The DB scenario even makes the loudest symptom (gateway 504) differ from the root cause (slow query in orders), which tests real reasoning.
- **Trade-offs:** Behaviour is simulated through flags, not real code rollouts. The Deploy agent sees a realistic diff, but the code running is the flag-guarded path.

## D16. Answer isolation: injection leaves no trace in telemetry
- **Decision:** `/admin/*` (chaos control) is skipped by the request middleware and metrics, and uvicorn's access log is disabled.
- **Why:** If an agent could read "PUT /admin/chaos strict_currency=true" in Loki, evals would measure cheating, not investigation.
- **Lesson (a real bug we caught):** The first version disabled uvicorn's access log with a CLI flag, but our logging setup then turned propagation back on, so `/admin` calls appeared in logs. It was caught by checking the live stack, then fixed and covered by a test. Unit tests alone didn't catch it; checking the running system did.

## D17. Open-loop load generator
- **Decision:** Requests start on a schedule (Poisson arrivals at ~5 rps) whether or not earlier ones finished.
- **Why:** Real users don't wait for each other. A closed loop (send → wait → send) slows down automatically when the system slows down, which would *hide* pool exhaustion and timeouts.

## D18. Database-per-service
- **Decision:** `orders` has its own Postgres database and user, created by an init script. The investigator's own data (Phase 4) lives in the separate `rca` database.
- **Why:** A standard microservice rule: one service owns its data, and others go through its API. It also keeps the system under investigation separate from the tool investigating it.
- **Trade-offs:** One Postgres *server* is shared to save resources, so a server-level outage hits both. In production each would typically have its own instance.

---
## Hardening pass (end of Phase 1)

## D19. Typed settings per service
- **Decision:** `sandbox_common.config.ServiceSettings` (version, log level) is subclassed by each service: `GatewaySettings`, `OrdersSettings`, `PaymentsSettings`. They replace scattered `os.environ.get(...)` calls. `create_app(service, settings)` takes the settings object.
- **Why:** Same reasons as D9: one place to see every knob, validated types, defaults for local runs. Timeouts and pool sizes became config, so tests can shrink them (e.g. pool size 1, 0.2s timeout) to trigger pool exhaustion in milliseconds.
- **Trade-offs:** Settings are created at import time (module-level `settings = ...`), so tests change them with `monkeypatch.setattr` before the app starts. A dependency-injection approach (`Depends(get_settings)`) is more flexible but adds ceremony to every handler.

## D20. Schema migrations instead of "create if missing"
- **Decision:** `orders_service/migrations/NNN_name.sql` files are applied once, in order, and recorded in a `schema_migrations` table. A Postgres advisory lock makes sure only one replica migrates at a time.
- **Why:** Schemas change over time. Versioned migrations make every change explicit, reviewable and repeatable on any database. `CREATE TABLE IF NOT EXISTS` at startup can't add a column later.
- **Alternatives:** Alembic (the standard Python tool, with auto-generation and downgrades) is overkill for one table with no ORM. Our runner is about 30 lines, and the concepts are the same, which is what matters in an interview.
- **Concept, advisory lock:** A lock on an arbitrary number, not on a table. `pg_advisory_xact_lock(id)` blocks other sessions asking for the same id until our transaction ends. If 3 orders replicas start at once, they migrate one after another, never at the same time.

## D21. Typed API contracts at every boundary
- **Decision:** Every endpoint has Pydantic request and response models (`CheckoutRequest`, `OrderIn`/`Order`, `ChargeRequest`/`ChargeResponse`). The gateway validates at the edge, so bad input gets a 422 and never reaches internal services. Services keep their *own* copy of the models they need from another service instead of importing its code.
- **Why:** The contract is explicit, validated and documented (FastAPI generates OpenAPI from it). Not sharing code between services keeps them independently deployable; in larger companies a generated client or a shared schema plays this role.
- **Side effect, a more realistic planted bug:** With a typed request, the 1.4.0 bug became `request.currency.upper()` on an `Optional[str]` → `AttributeError: 'NoneType' object has no attribute 'upper'`. Strict mypy flags exactly this line (the `# type: ignore` is part of the plant), which is a real argument for strict typing.
- **Gateway proxying:** The gateway returns the upstream body as raw bytes (`_proxy`) and never parses it, so a non-JSON error from orders is passed through instead of crashing the gateway too.

## D22. Chaos endpoints are deliberately unauthenticated
- **Decision:** `/admin/*` has no auth.
- **Why:** The sandbox only runs on localhost. Auth would add code without teaching anything about the investigator.
- **What production would do:** Put a control plane like this on an internal-only network or port, behind auth (mTLS or a token), and audit-log every call to a separate log stream that the agents can't read.

## D23. Testing strategy: fakes for HTTP, real Postgres for the database
- **Decision:**
  - Service-to-service HTTP calls are faked with `httpx.MockTransport` (in-process; no network).
  - `orders` is tested against a real, throwaway `orders_test` database (marked `integration`, skipped if Postgres isn't running).
- **Why:** HTTP fakes are cheap and precise; they let us simulate timeouts and connection errors on demand. But orders' important behaviour lives in Postgres (migrations, the pool, pool exhaustion). A fake asyncpg would only test the fake. Industry practice is the same: mock what's outside your boundary, use the real thing for your own database (often with Testcontainers).
- **Trade-offs:** Integration tests need Docker running and are slower (~4s total). `pytest -m "not integration"` runs only the fast ones.

---
## Phase 2: Agent MVP

## D24. Agent tool design
- **Decision:** Each tool is a plain function in `investigator/tools/` that returns a Pydantic model. The HTTP tools (`loki_query`, `prom_query_range`, `list_metrics`) are `async` and take an `httpx.AsyncClient` and a base URL. The file tools (`list_deploys`, `get_deploy_diff`, `get_topology`) take paths. The graph layer (next step) wraps them for the LLM and fills in the client, URLs and paths from config.
- **Why plain functions:** They're testable without any LLM or LangGraph: pass a `MockTransport` client or a temp file and check the result. Framework code stays in one thin layer.
- **Time windows are relative (`minutes`, `since_hours`), anchored to an injectable `now`:** LLMs are bad at timestamp arithmetic and don't reliably know the current time. The graph will pin `now` to the investigation's start, so a query re-run later (by the Judge in Phase 3) covers the same window.
- **Compact results by design:** Loki lines are capped at 800 chars, and tracebacks keep their *last* 5 meaningful lines, because the exception is at the end (the recorded traceback was 3.3KB, mostly framework frames). Prometheus returns at most 10 series and about 20 points each, with min/max/last per series, sorted by peak so truncation drops the quiet ones. `list_metrics` hides runtime internals and collapses a histogram's `_bucket/_count/_sum` into one entry.
- **`ToolError` vs. everything else:** A bad LogQL/PromQL query or an unknown deploy id raises `ToolError`; its message goes back to the model so it can fix its call. Outages (5xx, timeouts) raise normal exceptions and are handled by the worker's retries and failure logic instead. The model can't fix an outage by rewriting a query.
- **No ground truth reachable:** Tools only see Loki, Prometheus, the deploy log and the topology, the same things an on-call engineer sees. `diff_file` (an internal detail of the log) isn't exposed; the agent gets a diff by deploy id.
- **Topology as JSON, not YAML:** The plan said `topology.yaml`, but JSON needs no extra dependency and Pydantic parses it directly (`model_validate_json`).
- **Trade-offs:** `loki_query` only supports log queries, not LogQL metric queries like `count_over_time`; the Metrics agent covers counts. Relative windows assume the investigation runs close to the incident; replaying an old incident would need an explicit end time.
- **Testing:** Fixtures were recorded from the live sandbox during `bad-deploy-payments` (real Loki/Prometheus JSON and real error bodies), so tests check the shapes the APIs really return.

## D25. Graph shape: Planner → 3 parallel workers → Reporter
- **Decision:** `StateGraph` with three nodes. The Planner returns a `PlannerOutput` with **one field per worker** (`logs_task`, `metrics_task`, `deploy_task`), and a conditional edge turns it into three `Send("worker", ...)` calls that run in parallel. Workers return one-item lists that the `findings` and `usage` reducers (`operator.add`) append. The Reporter runs after all workers finish.
- **Why one field per worker, not `tasks: list[Task]`:** The schema itself guarantees each worker gets exactly one task, with no validation code. In Phase 3 the Judge sends follow-ups to only *some* workers, so the state already stores a `list[Task]` and the dispatch code won't change.
- **Why `Send` and not three fixed edges:** Fixed edges always run all three. `Send` runs one worker per task, so the Judge loop can re-run just the worker that needs more evidence.
- **Dependencies are injected (`Deps`):** Models, the toolbox factory and the topology are passed into `build_graph`. Tests pass a scripted fake model and fake tools, and the real CLI passes `ChatAnthropic` and the real tools.
- **No evidence, no Reporter call:** If every worker failed, the Reporter returns an `unknown` report without calling the model. Paying a model to guess from nothing would only produce a confident-sounding hallucination.

## D26. A hand-written worker loop instead of a prebuilt ReAct agent
- **Decision:** `WorkerRun` is our own ~80-line loop: call the model with tools bound, run the tool calls, append results, repeat, until the model calls `submit_finding`.
- **Why:** The project's guarantees live in this loop, so they should be explicit and tested:
  - a **tool-call budget** (after it, only `submit_finding` is bound, and extra parallel calls get a "not run" answer, since every tool call must get a result);
  - a **timeout** (`asyncio.timeout`) around the whole worker;
  - **retries with exponential backoff** for transient backend errors (`httpx.HTTPError`), but not for `ToolError`;
  - **fixable mistakes go back to the model** (bad query, invalid args, invalid submission), so it can correct itself;
  - **any other failure becomes `Finding(status="failed")`**, never an exception that would stop the graph.
- **Alternatives:** LangChain's `create_agent` / LangGraph's prebuilt ReAct agent would be less code, but the budget, failure and submission rules would be hidden in framework options. Worth mentioning in an interview as the faster path.
- **Structured result through a tool:** The worker finishes by *calling* `submit_finding` (its args are the `FindingSubmission` schema), which fits naturally into a tool loop. We don't force that call (`tool_choice`): Claude's newest models reject forced tool use, so the prompt asks for it and the loop nudges.

## D27. Structured output: `method="json_schema"`, and effort per role
- **Decision:** Planner and Reporter use `with_structured_output(Model, method="json_schema", include_raw=True)`.
- **Why:** `json_schema` uses Claude's native structured outputs (the response is constrained to the schema). LangChain's default, `function_calling`, forces a tool call, which Sonnet 5.5 rejects with a 400. `include_raw=True` keeps the raw message so we can count tokens.
- **Effort:** Claude's newest models always think before answering; `effort` controls how much. Planner and Reporter run at `medium`, workers at `low`: workers make many small tool decisions, and the reasoning that matters happens in planning and reporting. All three are in config, to tune with evals in Phase 3.
- **Cost tracking:** Every LLM call records its tokens (`LLMCall`) in the state, and the CLI prints the run's cost from a price table. Measured cost beats an estimate.

## D28. Live progress through LangGraph's custom stream
- **Decision:** Workers emit a `ToolCallEvent` for every tool call through `get_stream_writer()`. The CLI uses `astream(stream_mode=["custom", "updates", "values"])` to print tool calls, each node's result as it finishes, and the final state.
- **Why:** An investigation takes about a minute. Showing what each agent is doing makes it debuggable now and is exactly the event stream the UI needs in Phase 4 (served over SSE).
