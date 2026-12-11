# CLAUDE.md

## Project
Incident Root-Cause Investigator: a LangGraph multi-agent system that investigates alerts in a sandbox microservice system. A Planner sends work to parallel Workers (Logs, Metrics, Deploy), a Judge verifies their evidence, and a Reporter writes the RCA. Accuracy is scored against injected faults with known root causes.

This is a portfolio project for AI engineer / backend roles. I must be able to explain every design decision in an interview.

**`PLAN.md` is the source of truth** for architecture, scope and phases. Read it before starting any phase.

## Learning is a main goal (top-priority rules)
I'm building this to learn, and this project will be on my CV. Shipping code I don't understand is a failure, even if it works.

- **Explain before building.** Before each phase or major component, give a short explanation: what we're building, the concepts involved, and the approach. Then build.
- **Every decision gets logged** in `docs/learning/decisions.md` (ADR style): context, options considered, what we chose, why, trade-offs. Add the entry in the same step as the code, not later.
- **Every new library gets logged** in `docs/learning/libraries.md` before it's added: what it is, what problem it solves here, alternatives and why we didn't pick them, the core concepts/APIs we use, and a link to its official docs.
- **Teach the concepts.** When using something non-trivial (LangGraph Send/reducers/checkpointers, SSE, PromQL/LogQL, async patterns, Pydantic structured output, etc.), explain the concept in plain words with a tiny example from our code. Add it to the phase's notes.
- **End every phase with interview prep** in `docs/learning/phase-N.md`: a summary of what was built, a walkthrough of the code to read in order (file paths), key concepts, and 5–10 interview questions with short model answers ("Why LangGraph and not plain SDK calls?", "What happens if a worker hangs?").
- **Walk me through it before any quiz.** After building a phase, explain it step by step in chat: folder structure, what each component is for, how components depend on each other, the request/data flow, and how the key parts are implemented (with short code excerpts). Go at a teaching pace, not a status-report pace. Only ask questions after I've confirmed I understand the walkthrough.
- **Check my understanding.** At the end of each phase, ask me 2–3 questions about what we built. If my answer is wrong or vague, explain again before moving on.
- **Let me write some of it.** For small, important pieces (a node, a tool, a reducer), offer to let me write it first with hints, then review my version.
- **Prefer clarity over cleverness.** If there's a simpler way that I can explain more easily and that's good enough, choose it and note the more advanced option in the decision log.
- **Admit trade-offs and weak spots.** Be honest about what the design doesn't handle well. Interviewers will ask about limitations.

## Stack
Python 3.12, uv, LangGraph, langchain-anthropic, FastAPI, Pydantic v2, Postgres, Prometheus, Loki, Docker Compose, pytest, React + Vite + Tailwind (ui/).

## Layout
- `sandbox/`: the target system (services, chaos flags, loadgen, deploy log)
- `investigator/`: agent graph, tools, API
- `evals/`: scenarios + runner
- `ui/`: web UI
- `infra/`: Prometheus / Loki / Grafana config
- `docs/learning/`: decision log, library notes, per-phase notes and interview prep

## Commands
- Install everything (all workspace packages): `uv sync --all-packages`
- Start stack: `docker compose up -d --build --wait`
- Chaos: `uv run chaos list | inject <scenario> | status | reset` (always `reset` after)
- Tests: `uv run pytest` (integration tests need `docker compose up -d postgres rca-db`; fast only: `-m "not integration"`)
- Lint/format: `uv run ruff check . && uv run ruff format .`
- Types: `uv run mypy investigator sandbox tests evals`
- UIs: Grafana http://localhost:3000, Prometheus :9090, Loki :3100, Alloy :12345
- Sandbox ports: gateway 8081, orders 8082, payments 8083, Postgres 55432
- Investigator: API :8000 (docs at /docs), its own Postgres `rca-db` :55433 (D38)
- Run investigation (CLI, Phase 2): `uv run python -m investigator "<alert>"`
- API (Phase 4): `uv run uvicorn investigator.api.app:create_app --factory --port 8000` (needs `docker compose up -d rca-db`)
- Lab API (Phase 5, demo fault injection): `uv run uvicorn evals.lab:create_lab --factory --port 8090`
- UI (Phase 5): `cd ui && npm install && npm run dev` → http://localhost:5173 (proxies `/api` → :8000, `/lab` → :8090)
- UI checks: `cd ui && npm run lint && npm run typecheck && npm test && npm run build`
- Regenerate UI API types after changing API schemas: `cd ui && npm run gen:api`
- Evals (Phase 3): `uv run python -m evals.runner [--only <scenario>...] [--repeat N] [--label name]` (real API, ~$0.08 per setup per scenario and ~7 min per scenario with the 300s cooldown; results in `evals/results/`)
- Comparison study (Phase 7): add `--setups full no_judge single_agent` (all setups run against one injected incident); `--split tuned|held_out|hard` picks a scenario set (D46, D48)
- Replay demo (Phase 8, static, no API key): `cd ui && npm run dev:demo` (dev) / `npm run build:demo` (output `ui/dist`); re-export recorded runs with `uv run python -m evals.demo` (writes `ui/public/demo/`, refuses anything that looks like a key) (D50)
- Releases: Cloudflare Pages deploys the demo (https://incident-rca-agents.pages.dev) from the `production` branch; `main` is development. A release is a merge of `main` into `production`.

## Workflow rules
- Work one phase at a time, in the order in `PLAN.md`. Don't start the next phase until I confirm the current one works.
- Don't add features, dependencies or services outside the plan without asking. Suggest them first.
- When a phase is done, tick it off in `PLAN.md`, write `docs/learning/phase-N.md`, and give me a short summary: what was built and how to run it.
- Run tests and lint before saying something is done. If something fails or was skipped, say so.
- Never commit or push unless I ask.
- From Phase 5: work on a feature branch and open a pull request; CI (`.github/workflows/ci.yml`) must pass before merging.

## Code rules
- **Quality bar: production-style code** that would pass review at a good company. Typed settings per component, typed API contracts (Pydantic request/response models, never `dict[str, Any]` at boundaries), schema changes through migrations, and tests for every component (unit tests with fakes, plus integration tests against real dependencies where it matters).
- Comments explain *why* (intent, trade-offs, non-obvious behaviour), never *what* the code already says.
- Type hints everywhere. Pydantic models for all agent inputs and outputs, tool results and API schemas. No raw dicts passed between layers.
- Async I/O in the API and tools (`httpx.AsyncClient`, async Postgres).
- Config only through `investigator/config.py` (pydantic-settings, reading from `.env`). No hardcoded URLs, model names or keys.
- Keep functions small and names clear. Comments only where the *why* isn't obvious. No banner comments, no emoji, no docstrings that just repeat the function name.
- Don't over-engineer: no abstract base classes or plugin systems unless there are at least two real implementations.
- Use the `logging` module with structured logs, not `print` (except CLI output).

## Agent rules
- Model names come from config: Sonnet for Planner/Judge/Reporter, Haiku for Workers.
- Every worker has a max tool-call limit, a timeout and retries with backoff. If a worker fails it returns `status=failed`. One failed worker must not crash the investigation.
- Every `Finding` must cite evidence as `{tool, query, snippet}`. The Judge's deterministic check re-runs the query. Never weaken or skip this check to make evals pass.
- The Judge feedback loop must have a hard cap (default 2 iterations).
- Prompts live in their own files/constants in `investigator/graph/prompts/`, not inline in node logic.
- Tools return truncated, compact results (limit lines/series) to keep token cost down.
- Sandbox ground truth (scenario answers, chaos flags) must never be reachable from agent tools. The agents may only see what a real on-call engineer would see.

## Testing rules
- Unit tests never call the real Claude API. Use a fake/stub chat model.
- Test the graph routing (fan-out, Judge loop cap, partial failure) with stubbed nodes.
- Test tools against recorded Loki/Prometheus responses (fixtures), not live services.
- Real-LLM runs happen only in `evals/` and are run by hand.

## Security
- Never commit `.env`, API keys or eval results containing keys. Keep `.env.example` updated.
- `ANTHROPIC_API_KEY` comes only from the environment.
