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

## Phase 3: Judge + evals

## D29. The Judge: deterministic evidence check first, LLM review second
- **Decision:** A `judge` node runs after every worker round. Layer 1 (`verify.py`, plain code) checks each evidence item: the cited query must match a call the worker really made (workers now record their successful calls with full arguments as `ToolRecord`s), that call is re-run with the same arguments and the same `now`, and the snippet must appear in the result. Layer 2 (Sonnet, `JudgeReview`) reads the findings with each item marked VERIFIED or REJECTED and decides `accept` or `needs_more` with up to 3 follow-up tasks.
- **Why code first:** Hallucinated evidence is the failure that matters most in an RCA tool, and an LLM reviewer can be convinced by a plausible quote. A substring check can't. The LLM layer handles what code can't: whether the evidence actually supports the claim, and whether competing explanations are ruled out.
- **Why match against the recorded call:** Evidence only carries the query string, not `minutes` or `limit`. Looking up the worker's own call gives the exact arguments to re-run, and a query the worker never ran is rejected outright.
- **Snippet matching:** Logs and diffs need the text verbatim (case and whitespace ignored, `...` allowed for omitted parts). Metrics use a numbers mode, since models restate values instead of copying JSON: every decimal value quoted must exist in the result at the precision quoted (`2.73` matches `2.734`), and at least one number must match. The echoed `query` field is excluded, so numbers from the query itself (`0.95` in `histogram_quantile(0.95, ...)`) can't count as evidence.
- **The Reporter only sees verified evidence** plus the Judge's assessment, and its prompt forbids mechanisms no finding states (the Phase 2 run 3 hallucination).
- **Trade-offs:** The numbers mode is a heuristic: a model that converts `0.28` to `28%` is rejected, and a snippet with only common integers is weak evidence. Re-running costs a few backend queries per round (cached per distinct call). If a backend goes down between the worker's call and the re-run, the evidence is rejected; that's conservative, and the reason is recorded.

## D30. The feedback loop: follow-ups go straight from the Judge to the workers, capped
- **Decision:** A conditional edge after the Judge (`after_judge` in `routing.py`) returns `"reporter"` or a list of `Send("worker", ...)`, one per follow-up task. It goes to the reporter when the Judge accepts, when it gives no follow-ups, or when `judge_rounds > judge_max_iterations` (default 2 follow-up rounds). Findings carry a `round` number, so each review verifies only the new round's evidence.
- **Deviation from PLAN.md:** The plan routed `needs_more` back through the Planner. The Judge already writes specific follow-up tasks, so a Planner pass would add a Sonnet call that only rephrases them. Going straight to the workers is simpler and cheaper.
- **Why the cap lives in routing, not in the prompt:** A model told "you have 0 rounds left" usually complies, but the guarantee that the loop ends must not depend on a model. The prompt shows the rounds left so the Judge doesn't waste its review; the code enforces the limit.
- **Routing functions only read state:** `judge_rounds` is written by the Judge node; the routing function only decides. That keeps the loop easy to test (`test_routing.py` checks every branch with a plain dict).
- **Edge case:** `needs_more` with no follow-ups goes to the reporter. Returning an empty list of `Send`s would end the graph without a report.

## D31. Ten fault scenarios, including red herrings and a fault in the alerting service
- **Decision:** Seven new chaos scenarios: mild provider latency (a latency alert, no errors), provider errors, an orders memory leak shipped in a deploy, a gateway config rollout that lowers its timeout to orders to 100ms, Postgres stopped, and two red herrings (a harmless gateway deploy landing as the provider slows; loud payments deprecation warnings during orders' pool exhaustion). New flags in `ChaosState`; `docker compose stop/start` for Postgres. Inject/reset logic moved from the CLI to `sandbox_chaos/control.py`, so the eval runner and the CLI share it.
- **Why these:** They cover every root-cause category, three alert types (5xx, latency, memory), and the classic RCA traps: the alerting service being the cause (gateway timeout), a deploy that's suspicious but innocent, and noise that's louder than the signal.
- **Calibrated live before any LLM run:** Each scenario was injected and checked in Prometheus and Loki with a script. A 150ms gateway timeout produced zero errors (normal checkouts take about 100ms), so it became 100ms (about 30% of checkouts fail). The leak was halved to 128KB/order so a long investigation can't push orders into its 256MB container limit and turn the scenario into a crash.
- **Config change is its own category:** `config_change` was added. Without it, a bad timeout rollout has no right answer between `code_change` and `infrastructure`. The `RCAReport` schema now defines every category and names the components (service names, `postgres`, `payment provider`), so scoring measures reasoning, not naming.
- **Trade-offs:** After a leak, Python doesn't return all freed memory to the OS, so orders' RSS stays about 20MB higher until the container restarts. Stopping Postgres also stops the investigator's own database once Phase 4 stores runs there; a separate database for the investigator would fix that.

## D32. Evals: exact-match accuracy, an LLM-graded explanation, and a fixed procedure
- **Decision:** `evals/scenarios/*.toml` hold the fault, the alert, the warmup and the ground truth (accepted service names, accepted categories, the mechanism in words). `uv run python -m evals.runner` does reset → 90s cooldown → inject → warmup → investigate → reset → score for each scenario, and writes the full results as JSON (gitignored) and a markdown table.
- **Scoring:** The headline is an exact match on service *and* category. The explanation is graded by an LLM against the known mechanism, because a correct mechanism can be worded many ways and a keyword list would be brittle. We also record evidence rejected by the Judge, Judge rounds, cost and time.
- **TOML, not YAML:** `tomllib` is in the standard library, so no new dependency, and it's still easy to write by hand.
- **Boundaries:** Ground truth lives only in `evals/` and the sandbox. `tests/investigator/test_boundaries.py` fails if anything in `investigator/` imports `evals`, `sandbox_chaos` or `sandbox_common`.
- **The cooldown:** Measured live: 20s after resetting a Postgres outage, 9% of gateway requests were still counted as 5xx in a 30s rate window. Without a cooldown, the previous scenario leaks into the next one, which is exactly what went wrong in Phase 2.
- **Measure the measurement:** The first smoke run showed 11/26 evidence items rejected. Checking each one showed 9 were false rejections: agents quoted the result as the JSON they saw (`{"deploys":[],"total":0}`), while the verifier only searched values. The verifier now searches the compact JSON the model saw plus the plain values. It still accepts only text that is really in the result, so this fixes a measurement bug without weakening the check.
- **Trade-offs:** One run per scenario is noisy (LLMs vary run to run); `--repeat` exists for that, at a proportional cost. The LLM grader can itself be wrong, so it's a secondary number, never the headline. Ten scenarios is a small test set: accuracy is reported as x/10, not as a precise percentage.

## D33. Anchor the investigation to the alert's start time
- **Context (measured):** The baseline eval scored 7/10. All three failures came from earlier incidents: agents queried 60-180 minute windows and blamed leftovers from scenarios run minutes before (pool exhaustion, a stopped database). The two "explanation wrong" runs hedged for the same reason: truncated, mixed logs hid the order of events.
- **Decision:** The state carries `fired_at`, the time the alert started firing, as real alerting systems report it (Alertmanager's `startsAt`). Every prompt shows it with "N minutes after the alert fired" spelled out. Log and metric tools default to a window from 5 minutes before the alert (the healthy baseline) until now, and the worker prompt says that problems that ended before the alert are a separate incident. The eval runner sets `fired_at` 30s after injection; the CLI takes `--firing-for MINUTES`.
- **Why a default window and not a hard limit:** Agents can still look further back when they need to (a slow leak, a deploy yesterday). The default makes the right window the easy one, and the prompt explains why.
- **Same round, smaller fixes from the baseline:** `list_metrics` without a service lists every service's metrics with a `services` field (one call instead of three, out of a budget of six); the Deploy agent lists deploys once; workers must not cite calls that failed or never ran; LogQL has no `or`; the Reporter must name a mechanism that verified evidence shows and nothing contradicts ("unproven is not unlikely").
- **Trade-off:** In the evals, `fired_at` comes from the runner, which knows when the fault was injected; that's a slightly cleaner start time than a real alert's, which depends on thresholds and evaluation intervals. Real alert start times are typically within a minute or two of the onset, and the 5-minute baseline covers that.

## D34. Tracebacks keep the frames that say what failed; the cause must be active at the alert
- **Context (measured):** After D33 the eval scored 8/10. Postgres-down was answered "orders (infrastructure)": the agents saw `socket.gaierror: Name or service not known` and said, correctly, that the logs didn't show which host failed. The full traceback did: `asyncpg/pool.py ... _get_new_connection`, i.e. the database driver. The Loki tool (D24) kept only the last 5 traceback lines, and in async code those are asyncio and socket plumbing. In slow-payment-provider-mild, the agents found database errors that ended before the alert fired (left over from the previous scenario), noted that they had ended, and the Judge still chose them as the cause.
- **Decision:** `_compact_traceback` keeps the exception line plus the last 4 frames from `site-packages` (the service's own code and its libraries), each as `path:line in func: code`. The Judge prompt now says the cause must be active when the alert fired, and the `minutes` argument's description says why wider windows mislead.
- **Why a tool fix and not a prompt fix for the traceback:** No prompt can recover information the tool threw away. Evals found a weakness in a design decision from Phase 2 that unit tests couldn't, because the unit-test fixture (a synchronous AttributeError) had its answer in the last lines.
- **Trade-off:** Four frames is a heuristic; a deeper library stack could still push the service's own frame out. The exception line and the closest library frames are what matter most for a first diagnosis.

## D35. Investigations run as background jobs inside the API process
- **Context:** An investigation takes 30-75s. A request that waits that long hits proxy and browser timeouts, dies if the client goes away, and can't report progress.
- **Options considered:** (1) the request waits for the result; (2) a job queue with a broker and separate workers (Celery, arq, RQ); (3) `asyncio` tasks inside the API process.
- **Decision:** (3). `POST /investigations` saves a `queued` row, starts an `asyncio.Task` through a small `RunManager` and returns `202 Accepted` with a `Location` header. The `RunManager` limits concurrent runs with a semaphore (`MAX_CONCURRENT_INVESTIGATIONS`, default 2: each run costs money and queries the backends), puts a hard timeout on each run (`INVESTIGATION_TIMEOUT_SECONDS`, default 600) and turns any crash into `failed` with the error. Statuses: `queued` → `running` → `succeeded` | `failed`.
- **Why not a job queue:** One process and a few runs at a time don't need a broker, separate worker processes and their deployment. The work is I/O-bound (LLM and backend calls), which is what asyncio is good at.
- **Trade-off:** The jobs live in the API process, so a crash stops them (D37 handles that) and scaling to several API replicas would need either a shared queue or a "claim" column so two replicas don't run the same investigation. That's the point where a real job queue earns its place.

## D36. Live progress over SSE, backed by an event log in Postgres
- **Context:** The UI must show what the agents are doing as it happens, including for a user who opens the page late or whose connection drops.
- **Options considered:** WebSockets; SSE from an in-memory queue only; SSE from events saved in Postgres; client polling.
- **Decision:** Server-Sent Events from a saved event log. Every event (status changes, planner hypotheses, tool calls, findings, Judge verdicts, the report) is a typed Pydantic model, inserted into `investigation_events` with an increasing id, then a `Notifier` wakes the open streams. A stream calls `watch()` *before* reading the saved events, sends everything after the client's position, then waits; the event that arrives after the read sets the `asyncio.Event` it already holds, so nothing is missed. The SSE `id` is the row id, so a reconnecting browser's `Last-Event-ID` continues exactly where it stopped. The stream ends after the final status event. FastAPI's built-in SSE support sends the keep-alive pings.
- **Why SSE:** One-way server-to-browser data over plain HTTP, with automatic reconnection built into the browser's `EventSource`. WebSockets are for two-way traffic and need reconnection and replay written by hand.
- **Why saved events and not an in-memory queue:** Late joiners and reconnects get the full timeline, a finished investigation can be replayed, and events survive a restart. The database is the single source of truth; the notifier only says "look again".
- **Trade-off:** The notifier is in-process: with several API replicas, a stream on one replica wouldn't hear about events written by another until its 15s fallback poll. Postgres `LISTEN/NOTIFY` is the next step then. Event ids come from one sequence, which only orders correctly within one investigation (its events are written one at a time by one task), and that's all a stream needs.

## D37. Postgres checkpointing, so an interrupted investigation resumes
- **Context:** If the API process dies mid-investigation (deploy, crash, OOM), the run and the money spent on it shouldn't be lost.
- **Decision:** The graph compiles with LangGraph's `AsyncPostgresSaver`, and the investigation id is the checkpoint `thread_id`. `investigate()` is "start or continue": no saved state starts the run, a saved state with remaining steps continues it (`astream(None, config)`), and a finished state is returned as is. On startup the API restarts every `queued` or `running` investigation. `durability="sync"` saves each superstep before the next starts. Finished parallel workers are saved as "pending writes", so on resume only the unfinished ones run again (the resume test checks the tool call counts). Resumed runs keep the original `started_at`, so queries look at the same time window.
- **Driver:** psycopg 3, because the checkpointer requires it; our own tables use the same pool. The sandbox keeps asyncpg (D16).
- **Safe deserialization:** Checkpoints are restored with an explicit allowlist of the state's classes (`CHECKPOINT_TYPES`). Restoring arbitrary classes from stored data is how deserialization attacks work, and LangGraph warns that unlisted classes will be blocked in a future version. Anything else comes back as plain data.
- **Found by a live crash test (`kill -9` mid-run):** on resume LangGraph reports the restored workers' findings again as updates. The state was right (3 findings) but the timeline showed two findings twice. The `RunManager` now skips node outputs that the timeline already has.
- **Trade-off:** A worker that was halfway through its tool loop starts its loop over, so its tool calls before the crash are paid for twice and appear twice in the timeline. Checkpointing inside a worker's loop would fix that, at the cost of a much more complex worker.

## D38. The investigator has its own database, and the API takes alerts only
- **Context:** The investigator's data lived in the sandbox Postgres, which the `postgres-down` scenario stops. The plan also had `POST /investigations` accept a `scenario_id` that injects a fault.
- **Decision:** A separate `rca-db` container (port 55433) for investigations, events and checkpoints. The API takes an alert and an optional `fired_at` only; fault injection stays in the chaos CLI, and how the demo UI injects scenarios is decided in Phase 5.
- **Why:** A monitoring tool must not depend on the system it monitors, or it goes down during the incident it should explain. Keeping fault injection out of the investigator API keeps the ground-truth boundary (enforced by `test_boundaries.py`) intact.
- **Trade-off:** One more container (~30MB RAM), and the demo needs a separate way to inject faults.

## D39. The demo injects faults through a separate lab API
- **Context:** The UI should let you pick a scenario, break the sandbox and investigate, in one window. D38 kept fault injection out of the investigator API, so the ground-truth boundary stays intact.
- **Options considered:** a `scenario_id` on `POST /investigations` (rejected in D38: the investigator would import the answers); CLI only (no new code, but the demo needs a terminal); a separate lab API.
- **Decision:** A small FastAPI app in `evals/lab.py` (port 8090): `GET /scenarios`, `GET /status`, `POST /inject`, `POST /reset`. It reuses the eval scenarios (for the alert text and warm-up time) and the chaos `control` module. It never sends ground truth: only the fault's description and the alert. One inject or reset at a time (a lock, 409 when busy), and a second inject needs a reset first. It runs on the host, not in Docker, because `postgres-down` runs `docker compose stop`.
- **Why `evals/`:** That's where scenarios already live, and the investigator is already forbidden from importing it (`test_boundaries.py`). The UI talks to both APIs; the investigator never knows the lab exists.
- **Trade-off:** A third process to start for the demo. The lab can stop containers, so it must only listen on localhost; it has no auth and would never be deployed as is. The injected scenario is remembered in memory, so a lab restart forgets it (the services' flags still show).

## D40. UI: React + TypeScript + Vite, types generated from OpenAPI
- **Context:** One page: lab controls, a live timeline in worker lanes, the report and run totals.
- **Decision:**
  - Vite dev server with a proxy (`/api` → :8000, `/lab` → :8090), so the browser sees one origin and neither API needs CORS.
  - No router, no global store: `useState`/`useReducer`, and the investigation view is rendered with `key={id}` so switching investigations starts from clean state.
  - Events come in through the browser's `EventSource`. The hook closes the stream itself on the final status, because `EventSource` would otherwise reconnect after the server ends it.
  - A pure `buildTimeline(events)` folds the event list into lanes, Judge rounds and the report, so the logic is tested without rendering.
  - TypeScript types are generated with `openapi-typescript` from the FastAPI schemas (`npm run gen:api`); CI fails if they're stale. FastAPI doesn't describe the contents of an SSE stream, so `investigator/api/openapi.py` adds the event models to the schema. Fields with defaults are marked required in response schemas (`json_schema_serialization_defaults_required`), because the server always sends them; schemas sent to Claude are unchanged.
  - Evidence from Loki and Prometheus links to Grafana Explore with the same query, around the alert time, so a human can check it.
  - Look: a dark theme lifted off black (warm graphite, ivory text, champagne gold for the primary action and progress), with the colors named once in Tailwind's `@theme` (canvas, surface, ink, muted, line, gold, signal, ok, bad). A system serif for the few display lines (title, alert, root cause), system sans elsewhere, so no font dependency. The run view is an animated agent diagram (D42).
- **TypeScript 5.9, not 7:** The Vite template now uses TypeScript 7 (the new native compiler), but `openapi-typescript` needs TypeScript 5's compiler API. 5.9 is fully supported by every tool here; move to 7 once the tools do.
- **Trade-off:** Generated types add a step (and a CI check). Without a formatter in the UI yet, formatting is by hand.

## D41. CI on every pull request
- **Context:** From Phase 5 changes go through feature branches and pull requests (trunk-based, agreed before Phase 5).
- **Decision:** `.github/workflows/ci.yml` runs on pull requests and pushes to `main`: Python (ruff, ruff format check, mypy, fast pytest) and UI (generated types up to date, oxlint, typecheck, Vitest, build). No secrets: unit tests use fake models, so CI never calls Claude.
- **Integration tests (Phase 6):** the Python job starts two Postgres service containers with the same images, users and ports as `docker-compose.yml` (sandbox Postgres on 55432, `rca-db` on 55433), so the store, checkpoint/resume and orders tests run unchanged on every pull request.
- **Not in CI:** evals (real API, cost money, run by hand).

## D42. The run view is an animated agent diagram
- **Context:** The first version stacked the plan, three worker lanes and the Judge rounds, so a run meant a lot of scrolling, and the multi-agent flow (fan-out, Judge, send-back) was hard to see.
- **Decision:**
  - A diagram of the six agents (Planner → Logs / Metrics / Deploy → Judge → Reporter). Dots run along an arrow only while something is handed over (a task until the worker's first tool call, findings while the Judge checks them). When the Judge sends a worker back, a separate amber return arrow appears beside that worker's findings arrow, so the two form a visible loop, and it stays faintly amber afterwards. The Judge box shows its round. The working agent glows.
  - Below it, one detail panel for the selected agent: its task, numbered tool steps (click for the full arguments), its finding and what the Judge rejected. It follows the busy agent until you click one. When the run is over it shows the Judge, since the report is already beside it.
  - A moving arrow is labelled with what travels on it (task, findings, sent back, verdict); a live run shows an elapsed clock; when a run you started finishes with a fault still injected, the Lab reminds you to reset.
  - `buildFlow(timeline)` (pure, tested) derives every agent's and arrow's state from the same events as before, so nothing new is stored.
  - Replay: a finished run's saved events are played back at a readable pace (`useReplay`); the wait before each event is when its agent looks busy. Pause/Resume and 0.5× / 1× / 2× speed, so a viewer can stop on a verdict. While the Reporter writes, the panel stays on the Judge's verdict (the Reporter has nothing to show yet).
  - The planner event now includes each worker's task (`tasks`), which the backend already had. Events saved before this have none, so the field defaults to empty.
  - The report column has tabs (Summary, Timeline, Evidence). Evidence rows are one line each (check, tool, query) and expand to the snippet, the Judge's reason if rejected, and the Grafana link. The page itself never scrolls; only a long tab does.
  - Plain SVG + CSS, no animation library: SVG `<animateMotion>` for the dots, CSS keyframes for the glow. Both are off with "reduce motion".
- **Options considered:** Framer Motion (smoother layout transitions, one more dependency), React Flow (zoom/drag node graphs; too much for six fixed nodes). Showing each worker's reasoning text was left out: it would need a new event and prompt-adjacent changes checked by evals.
- **Trade-off:** The diagram has fixed positions, so a new agent means editing coordinates. On narrow screens it scrolls sideways.

## D43. Tracing with Langfuse, optional and wired in one place
**Context:** our `usage` list gives tokens and cost per agent, but not what happened inside a run: which prompt an agent got, what it answered, which tool call was slow. Debugging a wrong RCA meant reading the event log by hand.

**Options:**
1. Langfuse Cloud through its LangChain callback.
2. Self-hosted Langfuse in Docker (v3+ needs its own Postgres, ClickHouse, Redis and object storage).
3. LangSmith.
4. OpenTelemetry + Jaeger.

**Chosen:** 1. `investigator/tracing.py` builds the run config: a `CallbackHandler` plus metadata, the session id (the investigation id) and a tag. `investigate()` merges it into the graph's config, so the CLI, API and evals are all traced without touching agent code. It flushes after every run, off the event loop.

**Why:**
- No new services on the laptop; the free tier is enough.
- The callback sees every LangGraph node, model call and tool.
- Open source, so a company could self-host the same thing.

**Rules:**
- Off unless both keys are set. Test settings force it off, so tests and CI never send data.
- Tracing errors are logged, never raised: an investigation must not fail because Langfuse is down.
- The investigation id is the session id, so a run resumed after a crash appears in the same session.
- Only spans from Langfuse's own tracer (our callback) are exported (`should_export_span=is_langfuse_span`). The Anthropic SDK emits its own OpenTelemetry span per API call; the default filter exported those too, as one empty stand-alone trace per model call (found on the first live run).

**Trade-offs:**
- Prompts and tool results (sandbox logs and metrics) leave the machine. Fine for a sandbox; in a real company you'd self-host or mask (`mask_otel_spans`).
- Our own `usage` and cost stay the source of truth for the UI and evals; Langfuse duplicates them for exploration. Langfuse's cost figures come from its own price table and may differ slightly.
- A flush after each run adds a short wait at the end (in a thread, so the API stays responsive).

## D44. A comparison study: does each part of the design earn its cost?
**Context:** the evals showed the full design is accurate (29/30), but not that it needs a Planner, three specialists and a Judge. "Would one agent do as well?" was a question we couldn't answer.

**Setups** (one setting, `pipeline`; the API and UI always use `full`):
- **full:** Planner → Logs, Metrics, Deploy in parallel → Judge with the evidence check and follow-ups → Reporter.
- **no_judge:** the same, but the findings go straight to the Reporter. Its prompt variant doesn't claim anything was verified or reviewed, and it sees every finding, marked UNCHECKED.
- **single_agent:** one agent (the planner's Sonnet model) with every tool, the service map and all three specialists' guidance. It gets the combined budget of the three workers (3 × 6 tool calls, 3 × the timeout). Then the same Reporter.

**Choices that keep it fair:**
- **The same Reporter in every setup**, so differences come from how the investigation was done, not how it was written up.
- **One injection per scenario, all setups at once, with the same alert time**, so they see the same evidence. It also cuts two-thirds of the cooldown time.
- **The evidence check runs for every setup.** For B and C it runs after the investigation, while the fault is still injected, only to measure, never to change the answer. New metric: evidence in the final report that no verified check backs (rejected, altered or made up).
- **Held-out scenarios, with the prompts frozen** (tagged commit) before they run. A prompt change after seeing held-out results turns them into a training score, and the write-up has to say so.

**Options considered:** separate injections per setup (more cooldown time, and setups would see different incidents); a single agent on Haiku (cheaper, but a strawman: the natural baseline is one strong model doing everything); a single agent writing the RCA itself (a truer "single", but then the report-writing step differs too).

**Trade-offs:**
- The single agent is a fair baseline, but not the only one. A different prompt or tool layout might do better; we test one reasonable version.
- Small n: 20 scenarios with 1–2 runs each. A gap of 2–3 scenarios is noise.
- Running three setups at once triples the load on Loki and Prometheus for those minutes. That's fine for the sandbox, but it's a difference from the earlier evals.
- The "full" setup now has its own number against held-out faults, which may come out lower than 29/30. That's the point.

## D45. Workers quote one unbroken excerpt (prompt change before the freeze)
**Context:** live runs and evals had evidence rejected because a worker rebuilt a JSON record from memory, for example a deploy without its `"id"` field, or joined diff lines that weren't next to each other. The check was right; the quotes were wrong.

**Chosen:** two rules in the worker prompt:
- A snippet is one unbroken piece of the result, character for character. Use "..." to skip text in the middle (the check already supports it).
- The Deploy guide says: quote one field of a deploy, or one changed line of a diff.

**Not chosen:** loosening the check, for example fuzzy matching. That would make evals pass by weakening the guarantee, which CLAUDE.md forbids.

**Measured by:** the "full" setup's rejection rate on the tuned scenarios in the comparison study, against the 29/30 run on Dec 7. It's not a clean A/B: other things changed too, so the write-up treats it as a hint, not proof.

## D46. Ten held-out scenarios, written before any agent ran on them
**Context:** the 10 tuned scenarios were used to improve the prompts, so their score is partly a training score. Seven of them also fire the same alert ("High 5xx error rate on gateway POST /checkout"), so they test one kind of incident more than ten.

**Chosen:** 10 new scenarios, marked `split = "held_out"` in their TOML files:
- **A different alert in each one:** no successful checkouts, orders 5xx, lookup latency, charges dropped to zero, a checkout drop with no 5xx, payments latency, timeouts from orders to payments, lookup 4xx, a saturated DB pool, and checkout success rate.
- **A spread of causes:**
  - services: gateway 2, orders 3, payments 3, Postgres 1, the payment provider 1
  - categories: code change, config change, infrastructure and dependency errors
- **The latest deploy isn't always the cause:** a deploy is the cause in 6 of the 10. In 4 it isn't, and 2 of those 4 have a harmless decoy deploy just before, so "blame the latest deploy" can't score well.
- **New sandbox mechanics:**
  - stopping orders or payments (reset starts them again)
  - a background "maintenance job" that locks the orders table
  - Postgres logs lock waits (`log_lock_waits=on`)
  - six new chaos flags
- **Process:** every scenario and its answer was written and checked live (symptoms only, no agent run) before the prompts were frozen. Results are reported per split and never pooled.

**Options considered:** the user writing the faults (more independent, but slower; the user chose to have them written for them); changing the tuned scenarios' alerts (that would throw away the Dec 7 results we compare against); generating scenarios with an LLM (hard to make each one real and checkable in the sandbox).

**Trade-offs:**
- The same person (Claude) who wrote the prompts wrote the test set. They were written before any agent ran on them, and no prompt changes after the freeze, but it's still less independent than a third party's set.
- Each fault is still one clean cause in a small system. No incidents with several causes at once and no missing telemetry.
- Some answers allow more than one category where reasonable engineers would differ (CPU-bound code is a code change and a resource exhaustion; a table lock is infrastructure and a resource exhaustion).

## D47. What the comparison study showed, and what we do about it
**Context:** the study (D44) ran 3 setups × 20 scenarios × 2 runs at commit `c5e3e81` (tag `study-freeze`) for $8.29. On held-out scenarios: full 16/20, no Judge 17/20, single agent 18/20. The single agent was about 4× faster at the same cost.

**Findings:**
- **The multi-agent design didn't beat one agent** on this sandbox. With 3 services the evidence is rarely more than a couple of queries away, so parallel specialists add time without adding accuracy.
- **The Judge helps when signals mislead** (`postgres-down`, leftover signals from the previous incident), but it isn't a guarantee: once it agreed with blaming a decoy deploy.
- **A shared blind spot:** no setup read Postgres's own logs, so lock contention (`orders-table-lock`) went undiagnosed in all 6 runs.
- **A method flaw:** a 90-second cooldown is shorter than how far back the agents look, so signals leaked from one incident into the next. This caused 3 of No Judge's 6 failures.

**Chosen:**
- Report the result as it is. Keep the multi-agent design as the product (the API and UI still use `full`). Don't change the frozen prompts to fix the blind spot after seeing held-out results.
- Write the findings up in the README, including the method flaw.
- Spend no more API credit on reruns (about $1.35 of the $10 is left).

**Options considered:**
- **Fix the Postgres blind spot and rerun:** the held-out score would become a training score, and it's over budget.
- **Switch the product to the single agent:** this is reasonable for this sandbox, but the study can't tell us about bigger systems, where specialists and an evidence check may matter more. Kept as the main open question.
- **Rerun with a longer cooldown:** a cleaner result, but about $8 more.

**What we'd do next with more budget:**
1. Separate the incidents properly: query windows that start at the injection, or a cooldown longer than the agents' lookback.
2. Make the sandbox bigger and noisier: more services, background errors, and incidents with two causes at once.
3. Add a "datastore" guide to the worker prompts, then build a new held-out set to measure it.
4. Run more samples, so a gap of 2–3 runs means something.

**Trade-offs:** an honest negative result is less flashy than "97% accuracy", but it's the result that holds up in an interview. It also shows the eval harness works: it found a training-score effect, a prompt blind spot and a flaw in its own method.

## D48. Study 2: hard scenarios, to find where one agent stops being enough
**Context:** Study 1 (D47) couldn't tell the setups apart. Its scenarios have one clean cause each, so a single agent found the answer in a few queries (13s and about 3 pieces of evidence per run on average). That shows the scenarios were too easy for this question, not that specialists never help. A multi-agent design should pay off when an agent's first plausible story is wrong and only a second source shows it. Study 1 never tested that. The budget is about $5.

**Chosen:**
- **5 hard scenarios** (`HARD` in `scenarios.py`, `split = "hard"`), each built around a decoy and a cause that needs more than one source to confirm:
  - `release-train-amount-units`: three services deploy together. Orders 3.11.0 sends amounts in cents, so payments rejects large charges and overcharges the rest. The errors are in payments and so is the most recent deploy, but the cause is in orders.
  - `duplicate-charge-calls`: orders 3.12.0 calls payments twice per order. The doubled traffic hits the provider's rate limit, which looks like a provider outage. A payments SDK upgrade lands at the same time.
  - `provider-slow-with-slow-queries`: the provider slows to about 2s and charges time out. An orders query slows a little at the same time, but it's a side issue.
  - `provider-errors-in-noise`: the provider fails 20% of charges, while orders logs harmless analytics errors on every order, more of them than the real errors.
  - `payments-connection-per-charge`: payments 1.6.1 opens a new provider connection per charge. The provider latency metric doesn't include it, so the provider looks healthy and the slowness is inside payments. An orders logging deploy lands at the same time.
- **New sandbox behaviour to support them:**
  - Four chaos flags: `amount_in_cents`, `duplicate_charge_calls`, `analytics_errors`, `provider_connect_ms`.
  - Two provider rules that are always on: a single-charge limit of 10,000, and a rate limit of 6/s with a burst of 8. Normal traffic, about 4 charges/s with amounts of 5–300, never hits either.
  - Scenarios can record several deploys with one timestamp (`deploys` list), like a release train. The real one is recorded first, so it isn't the most recent.
- **Same setups, same frozen prompts.** Only the incidents change. They're written and checked live before any agent runs, then frozen. We run once and report whatever comes out. Changing tasks until multi-agent wins would make the result meaningless.
- **Fix Study 1's method flaw:** the default cooldown goes from 90s to 300s, longer than the agents' default 5-minute lookback before the alert. The previous incident has then aged out of every default query window.
- **Record each run's timeline** (`EvalRun.events`, with seconds since start) so Study 2's runs can be replayed in the Phase 8 demo at no extra cost.

**Options considered:**
- **A bigger sandbox with more services:** closer to where multi-agent designs are expected to help, but it's days of work, and every run would cost more.
- **Incidents with two real causes:** more realistic, but the report and scoring assume one root cause, so grading would get ambiguous.
- **Background noise that is always on:** it would also change the tuned and held-out scenarios and break comparison with Study 1. So the noise only starts with the hard scenario.
- **Tightening the single agent's budget:** it would make the single agent lose for a reason we chose, not one the task forced.

**Trade-offs and weak spots:**
- The hard set is designed on purpose to stress the single agent's tendency to stop early. It's a stress test, not a sample of typical incidents, and the write-up must say so.
- The same author wrote the decoys and the prompts.
- 5 scenarios × 2 runs = 10 runs per setup. Only a large gap would mean anything.
- Version metrics change at the moment of injection for every deploy in a scenario, so timing alone can't single out the bad deploy. That's intended.

**Result (Dec 11, commit `7a0a649`, tag `study2-freeze`, about $3.40 with the pilot):** every setup got every hard scenario right, 15/15 each. Mean cost was $0.065 (full), $0.045 (no Judge) and $0.094 (single agent). Mean time was 41s, 31s and 15s. The results file says `7a0a649-dirty` only because the pilot's results file was untracked at the time; no code changed after the tag.
- **Why the decoys didn't work:** in every scenario the decisive clue was one or two queries away. In three it was a bug visible in a deploy diff, and in two it was one clear metric. A strong model reads the diffs and checks the metric before answering, so the decoys only fool an agent that doesn't check.
- **What it did show:** multi-agent with cheap workers costs less than one strong agent at the same accuracy: about half without the Judge, 30% less with it. (Corrected Dec 11: this line first said "about half" for both. In Study 1 the full design and the single agent cost about the same.)
- **What I'd do differently:** screen each new scenario with the cheapest discriminating test first (the single agent alone, once), and only run every setup on scenarios it fails. Running everything at once cost about $3 to learn that the set was too easy.

## D49. Study 3: re-testing the one gap Study 1 found
**Context:** across Studies 1 and 2 (25 scenarios), the only scenario where the multi-agent design beat the single agent was `postgres-down`: full 2/2, single 0/2. Two runs against two could be luck. The user asked not to change the system or prompts any further, and about $1.65 was left.

**Chosen:** re-run `postgres-down` 4 more times with full and single agent on the same incident, with no system or prompt change (commit `7a0a649`). Stop and report before spending more.

**Result (about $0.57):** full 4/4 and single 1/4, so 6/6 against 1/6 with Study 1. Fisher's exact test gives one-sided p ≈ 0.008.
- **Why:** the single agent found "cannot resolve the postgres hostname" in orders' logs after 3–4 of its 18 allowed tool calls, said the reason was unclear, and blamed orders. The specialists made 11–22 calls between them and found "the database system is shutting down", which shows Postgres itself went down.
- **The Judge's part was small:** it sent the workers back in 1 of 6 runs. The win comes mainly from breadth: several agents searching different sources don't stop at the first plausible story.

**Options considered:**
- **A single agent on Haiku**, cost-matched to the workers: it would show what one cheap agent can do, but it adds little now that the strong single agent already fails here. Skipped to keep budget.
- **Building a bigger sandbox to find more such cases:** the right next step, but out of budget.

**Trade-offs and honesty notes:**
- It's one scenario, chosen after seeing results. The fresh runs make it a real test of that observation, but not proof that the pattern is general.
- It's a tuned scenario, so the worker prompts may have been fitted to it, which could favour the multi-agent setups.
- **The conclusion we claim:** one agent is enough when the answer is close at hand. Multi-agent earns its cost when the first plausible answer is wrong and only a wider search finds the real one.

## D50. The public demo is a static site that replays recorded runs
**Context:** the demo should show real investigations and the study results to anyone, at $0, with no API key in the deployment. PLAN.md said "UI + API on free tiers".

**Options considered:**
- **UI plus the API on a free tier** (Render, Fly.io) serving the saved runs: the API code would run as it is, but free backends sleep and take 30s or more to wake up, and a public server is one more thing to secure. The data never changes, so a server adds nothing.
- **A static site** that loads exported JSON files: no server, no key, nothing to attack, and free hosting that doesn't sleep.

**Chosen:** a static site.
- `evals/demo.py` exports what the demo needs into `ui/public/demo/`: one index (the studies' scores, the scenarios with their answers, a list of runs) and one file per replayable run (its result and timeline). Runs of the same study, scenario and attempt investigated the same incident, so the demo can show them side by side.
- Only Studies 2 and 3 recorded timelines, so only their 53 runs can be replayed. Study 1 is shown as scores.
- The export adds the "running" and "succeeded" status events the API would have streamed, at the start and at the run's full duration.
- **A recording bug it found:** `from_stream` turned only the `worker` node's output into finding events, so the single agent's finding was never recorded (the live UI never runs it, so nobody saw). Fixed for future runs. For the 26 recorded single-agent runs, the export adds the finding from the saved result, just before the report, at the report's time: its real time wasn't recorded. No score changes: the evaluation always read findings from the result.
- **The UI:** one display component (`RunView`) for both the live page and the demo. The demo plays at the recorded pace (1×, 2×, 4×) with a clock that can be scrubbed, and draws each run's real graph: full, no Judge or single agent. `vite --mode demo` builds only the demo app, so the public bundle contains no code that calls the API.
- **Pages:** a sticky bar with three sections, each sized to fit one screen on a desktop (spacing grows with the window's height above 720px). Overview explains the system and the study in three numbers, with one pulsing button into the Postgres-down incident: the one place the designs differ. An earlier version opened on that replay directly, but a visitor didn't yet know what they were watching. Incidents lists every replayable incident; one incident replays every setup on one clock at 2×, and one run shows the full detail. Results has the findings, the score table and how the comparison was kept fair. Routes live in the URL hash (`#/incident/study3/postgres-down/1`), so links can be shared and a static host needs no rewrite rules. A router library would add a dependency for five routes.
- **Credential guard:** the export checks every file before writing any, for Anthropic and Langfuse key formats and for the actual key values in the local settings. If anything matches, nothing is written.
- **Hosting:** Cloudflare Pages, free with a private repo and no bandwidth cap. It deploys from a `production` branch; `main` stays the development branch, and a release is a merge from `main` into `production`.

**Trade-offs:**
- The exported files (about 1.5 MB) are committed, so they must be re-exported by hand after a new study.
- Showing the scenarios' answers is fine here: the demo is for people, and no agent runs against it.
- The demo can't run a new investigation. That needs the local setup and an API key, as before.
