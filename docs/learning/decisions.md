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
