# incident-rca-agents

A multi-agent system that investigates production alerts and writes a root-cause analysis. It's built with LangGraph, Claude, FastAPI and React.

You give it an alert like "High 5xx error rate on gateway POST /checkout". A Planner splits the work between three specialist agents (Logs, Metrics, Deploy), which query Loki, Prometheus and a deploy history in parallel. A Judge re-runs every query they cite to check the evidence is real, and can send agents back for more. A Reporter writes the RCA.

Accuracy is measured, not assumed: a sandbox of microservices has 10 fault scenarios with known root causes, and an eval runner scores the agents against them.

**Results:** the right root cause in 29 of 30 runs (10 scenarios, 3 runs each), about $0.08 and 50 seconds per investigation.

## How it works

```mermaid
flowchart LR
    A[Alert] --> P[Planner<br/>hypotheses + tasks]
    P -->|Send| L[Logs agent<br/>LogQL on Loki]
    P -->|Send| M[Metrics agent<br/>PromQL on Prometheus]
    P -->|Send| D[Deploy agent<br/>deploy history + diffs]
    L --> J[Judge<br/>re-runs every cited query]
    M --> J
    D --> J
    J -->|needs more, at most 2 rounds| L & M & D
    J -->|accept| R[Reporter<br/>root cause, timeline, fix]
```

- **Planner** (Claude Sonnet): reads the alert and the service map, then writes hypotheses and one task per specialist.
- **Workers** (Claude Haiku): each runs a tool loop with a few read-only tools. Each has a tool-call limit, a timeout and retries. A failed worker returns `status=failed` and the investigation goes on without it.
- **Judge** (Sonnet), in two steps:
  1. **Code checks facts.** Every finding must cite evidence as `{tool, query, snippet}`. The Judge re-runs that query and checks the snippet is really in the result. A model can't talk its way past this.
  2. **The model makes the judgement call.** It weighs the verified evidence and either accepts or sends specific follow-up questions to specific workers. There are at most 2 extra rounds, so the loop always ends.
- **Reporter** (Sonnet): root cause, service, category, timeline, suggested fix, and the evidence with whether the Judge verified it.

The agents see only what an on-call engineer would see. The fault-injection controls and the scenario answers live in separate code that no agent tool can reach, and a test enforces it.

## What's in the repo

| Part | What it is |
|---|---|
| `sandbox/` | The system being investigated: `gateway → orders → payments` + Postgres (FastAPI), a load generator, a fake deploy history, and a `chaos` CLI that injects faults |
| `infra/` | Prometheus, Loki, Grafana Alloy (log shipping) and Grafana config |
| `investigator/graph/` | The LangGraph graph: Planner, workers (fan-out with `Send`), Judge loop, Reporter; prompts in `prompts/` |
| `investigator/tools/` | Async tools for Loki, Prometheus, deploys and the service map. Results are truncated to keep tokens down. |
| `investigator/api/` | FastAPI: start an investigation (202 + background run), live progress over Server-Sent Events, history in Postgres, resume after a crash from LangGraph checkpoints |
| `investigator/tracing.py` | Optional Langfuse tracing of every node, model call and tool |
| `evals/` | 10 scenarios with ground truth, the eval runner and scoring, and the lab API the UI uses to inject faults |
| `ui/` | React + TypeScript UI: inject a fault, watch the agents work on an animated diagram, read the report, replay past runs |
| `docs/learning/` | Decision log (43 decisions with options and trade-offs), library notes, and notes per build phase |

## Results

Each scenario injects a real fault into the running sandbox, waits for symptoms, and lets the agents investigate. The service and category must match the known answer exactly. A separate model grades whether the explanation matches the real mechanism.

| Scenario | What's broken | Root cause | Explanation | Judge rounds |
|---|---|---|---|---|
| bad-deploy-payments | A payments deploy with a bug | 3/3 | 3/3 | 2, 1, 2 |
| db-pool-exhaustion | A slow query holds orders' DB connections | 3/3 | 2/3 | 1, 1, 1 |
| pool-exhaustion-with-noise | Same, plus loud unrelated warnings in payments | 3/3 | 3/3 | 1, 2, 1 |
| postgres-down | The database is stopped | 2/3 | 2/3 | 2, 2, 3 |
| gateway-timeout-config | A config rollout sets the gateway's timeout too low | 3/3 | 3/3 | 1, 2, 2 |
| payment-provider-errors | The external payment provider returns errors | 3/3 | 3/3 | 2, 2, 1 |
| slow-payment-provider | The payment provider is very slow | 3/3 | 3/3 | 1, 1, 1 |
| slow-payment-provider-mild | The provider is a bit slow (latency alert, no errors) | 3/3 | 3/3 | 1, 2, 2 |
| slow-provider-with-harmless-deploy | Slow provider, plus an unrelated deploy as a decoy | 3/3 | 3/3 | 1, 1, 1 |
| memory-leak-orders | Orders leaks memory (memory alert) | 3/3 | 3/3 | 2, 1, 1 |
| **Total** | | **29/30** | **28/30** | 13 of 30 runs used a follow-up round |

Mean cost was $0.076 and mean time 49 seconds per investigation (commit `a2d59b3`, Dec 7). How it got there:

| Eval run | What changed | Root cause |
|---|---|---|
| baseline | first version of the Judge and prompts | 7/10 |
| alert-window | queries anchored to the alert's start time | 8/10 |
| traceback-timing | full tracebacks in log results; "the cause must be active when the alert fires" | 10/10 |
| repeat3 | no changes, every scenario 3 times | 29/30 |

Every fix came from reading failed runs one by one. One of them was a bug in the Loki tool that only the evals exposed: it kept only the last 5 traceback lines.

**What these numbers don't prove:** the prompts were tuned on these same 10 scenarios, so this is partly a training score. The honest next step is new scenarios kept out of tuning as a test set.

## Run it

Requirements: Docker, Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22+, and an Anthropic API key.

```bash
uv sync --all-packages
cp .env.example .env                      # add ANTHROPIC_API_KEY (Langfuse keys are optional)
docker compose up -d --build --wait       # sandbox, Prometheus, Loki, Grafana, Postgres
```

**With the UI** (three terminals):
```bash
uv run uvicorn investigator.api.app:create_app --factory --port 8000
uv run uvicorn evals.lab:create_lab --factory --port 8090
cd ui && npm install && npm run dev       # http://localhost:5173
```
Pick a scenario, click **Inject**, wait for the countdown, click **Investigate**, then **Reset** when done.

**From the command line:**
```bash
uv run chaos inject bad-deploy-payments   # break something (uv run chaos list for all)
uv run python -m investigator "High 5xx error rate on gateway POST /checkout"
uv run chaos reset
```

**Evals** (real API, about $0.08 and 4 minutes per scenario including cooldown):
```bash
uv run python -m evals.runner --only postgres-down --repeat 3 --label my-run
```

**Tests and checks** (no API key needed; tests use fake models):
```bash
docker compose up -d postgres rca-db      # for the integration tests
uv run pytest
uv run ruff check . && uv run mypy investigator sandbox tests evals
cd ui && npm run lint && npm run typecheck && npm test
```

Other UIs: Grafana http://localhost:3000, Prometheus :9090, API docs http://localhost:8000/docs.

## Design decisions

Every decision is logged in [`docs/learning/decisions.md`](docs/learning/decisions.md) with the options considered and the trade-offs. Some of the main ones:

- **LangGraph instead of plain SDK calls:** parallel fan-out with `Send`, a capped Judge loop as a conditional edge, reducers that merge parallel results, and checkpoints that let a crashed run resume without repeating finished steps.
- **Evidence checked by code, judgement by the model:** an LLM judge alone can be convinced by a confident, made-up quote. Re-running the query can't.
- **Sonnet for reasoning, Haiku for tool loops:** the workers make most of the calls, so the cheap model keeps cost near $0.08 per run.
- **Events, not polling:** each step is saved as an event. The UI streams them over SSE, a dropped connection resumes from `Last-Event-ID`, and replay just shows the same events again.
- **Types generated from the backend:** the UI's TypeScript types come from the FastAPI OpenAPI schema, and CI fails if they drift.

## Deploying it for real (not done)

This runs locally on purpose. A public demo would need:

- **Where it would run:** the UI is static files, so a CDN like Vercel. The API, sandbox and observability stack would go on one small VM or container host, and Postgres would be managed. The lab API would not be public.
- **Before opening it up:** login, a rate limit per user, a daily spending cap on the Anthropic key, and the investigation concurrency limit (already in the API) kept low.
- **Releases:** trunk-based, with CI on every pull request (already in place) and deploys from `main` by GitHub Actions. Secrets would live in GitHub Environments, never in the repo.
- **In a real company:** the sandbox would be replaced by the company's own Loki, Prometheus and CI/CD history, with read-only credentials. Alerts would arrive from Alertmanager webhooks instead of a form. Traces would go to a self-hosted Langfuse, so prompts and logs stay inside. A staging environment would run the eval suite before each release.

## Limitations

- The fault types are the ones in the sandbox. Real incidents with several causes at once, or with missing telemetry, aren't covered.
- The prompts were tuned on the scored scenarios (see Results).
- The Judge's decision to ask for more is the model's call. It sometimes accepts while evidence for a side claim was rejected, and says so in the report.
- Evals take about 40 minutes for all 10 scenarios, because of the cooldowns that keep runs from leaking into each other.
- No auth, so it's for local use only.

See [PLAN.md](PLAN.md) for the build plan and phases.
