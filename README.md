# incident-rca-agents

A multi-agent system that investigates production alerts and writes a root-cause analysis. It's built with LangGraph, Claude, FastAPI and React.

You give it an alert like "High 5xx error rate on gateway POST /checkout". A Planner splits the work between three specialist agents (Logs, Metrics, Deploy), which query Loki, Prometheus and a deploy history in parallel. A Judge re-runs every query they cite to check the evidence is real, and can send agents back for more. A Reporter writes the RCA.

Accuracy is measured, not assumed: a sandbox of microservices has 20 fault scenarios with known root causes, and an eval runner scores the agents against them.

**Results:** the right root cause in 16 of 20 runs on held-out scenarios the prompts were never tuned on (20/20 on the tuned ones), about $0.08 and 50 seconds per investigation. A controlled comparison found that **a single agent with the same tools did as well** (18/20) in a quarter of the time. The [comparison study](#comparison-study-does-the-multi-agent-design-earn-its-cost) explains where the Judge helps, where nothing helped, and what that says about the test system.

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
| `evals/` | 20 scenarios with ground truth (10 tuned, 10 held-out), the eval runner, scoring, the comparison setups' evidence audit, and the lab API the UI uses to inject faults |
| `ui/` | React + TypeScript UI: inject a fault, watch the agents work on an animated diagram, read the report, replay past runs |
| `docs/learning/` | Decision log (47 decisions with options and trade-offs), library notes, and notes per build phase |

## Results

Each scenario injects a real fault into the running sandbox, waits for symptoms, and lets the agents investigate. The service and category must match the known answer exactly. A separate model grades whether the explanation matches the real mechanism.

There are two sets of 10 scenarios:
- **Tuned:** used while improving the prompts, so their score is partly a training score.
- **Held-out:** written and checked in the sandbox before any agent ran on them, with the prompts frozen at the `study-freeze` tag. Each fires a different alert: lookup latency, a checkout drop with no 5xx, a saturated DB pool, payment charges dropping to zero, and more. In 4 of the 10, the latest deploy is not the cause.

### Comparison study: does the multi-agent design earn its cost?

Three setups investigated the same injected incidents (D44). Every setup ran at once against one injection, with the same alert time, 2 runs per scenario (commit `c5e3e81`, Dec 10):
- **Full:** Planner → Logs, Metrics and Deploy agents in parallel → Judge → Reporter.
- **No Judge:** the same, without the Judge.
- **Single agent:** one Sonnet agent with every tool and the three workers' combined budget, then the same Reporter.

| | Full | No Judge | Single agent |
|---|---|---|---|
| **Held-out: root cause correct** | **16/20** | **17/20** | **18/20** |
| Tuned: root cause correct | 20/20 | 17/20 | 18/20 |
| Mean cost per investigation | $0.076 | $0.047 | $0.078 |
| Mean time | 49s | 34s | 13s |
| Cited evidence rejected on re-run | 31/700 (4%) | 18/551 (3%) | 0/112 |
| Report evidence not backed by a verified check | 13/236 | 15/205 | 2/111 |

Held-out runs correct, out of 2 per setup:

| Scenario (alert) | Full | No Judge | Single |
|---|---|---|---|
| orders-down (no successful checkouts) | 2 | 2 | 2 |
| payments-down-after-orders-deploy (orders 5xx, decoy deploy) | 1 | 2 | 2 |
| slow-order-lookups (lookup latency) | 2 | 2 | 2 |
| provider-key-rotation (charges dropped to zero) | 2 | 2 | 2 |
| gateway-requires-currency (checkouts down, no 5xx) | 2 | 2 | 2 |
| payments-fraud-check-cpu (payments latency) | 2 | 2 | 2 |
| orders-payments-timeout-config (timeouts to payments) | 2 | 2 | 2 |
| gateway-lookup-route-config (lookup 4xx) | 2 | 2 | 2 |
| orders-table-lock (DB pool saturated) | 0 | 0 | 0 |
| provider-errors-with-payments-deploy (success rate, decoy deploy) | 1 | 1 | 2 |

**What it showed:**
- **On held-out scenarios, the multi-agent design did not beat one agent.** A gap of 2 runs out of 20 is noise, and the single agent was about 4× faster. The full setup's own drop, from 20/20 on tuned to 16/20 on held-out, is the training-score effect the held-out set was built to expose.
- **The Judge helps when signals mislead.** On `postgres-down`, full got 2/2 and the single agent 0/2 (0/3 with the pilot): it blamed orders, where the errors show up. Leftover signals from the previous incident also misled No Judge (below); full answered those runs correctly. It's not a sure thing: in one run the Judge agreed with blaming a decoy deploy.
- **One scenario beat every setup.** In `orders-table-lock`, all 6 runs found the saturated pool but guessed "a connection leak in orders". Not one queried Postgres's own logs, where "waiting for RowExclusiveLock" on the orders INSERT gives the answer. It's a blind spot in the prompts (the database is treated as something orders uses, not a service with its own logs), not a difference between designs. It's left unfixed: the prompts are frozen.
- **The sandbox is too easy to need specialists.** The single agent usually answered after 2–4 broad queries. With 3 services, the evidence is rarely more than a couple of queries away, so parallel specialists add cost and time without adding accuracy. A bigger system, with more services and noisier telemetry, is where the design would have to prove itself.
- **Quoting got better.** Rejected evidence in the full setup fell from 11% (Dec 7) to 4% after the quoting rule (D45). Other things changed too, so it's a strong hint, not a clean A/B.

**A flaw in the method, found in the results.** Scenarios run in alphabetical order, with a 90-second cooldown in between, and the agents look further back than 90 seconds. `payment-provider-errors` always followed `orders-table-lock`, and No Judge blamed the previous incident's pool exhaustion both times. The same happened once after `postgres-down`. That's 3 of No Judge's 6 failures. Every setup saw the same leftover signals, so the comparison stays fair, but the noise wasn't designed. The fix is a longer cooldown or limiting queries to after the injection. See D47.

**Earlier tuning runs** (full setup only, tuned scenarios, 3 runs each on Dec 7: 29/30):

| Eval run | What changed | Root cause |
|---|---|---|
| baseline | first version of the Judge and prompts | 7/10 |
| alert-window | queries anchored to the alert's start time | 8/10 |
| traceback-timing | full tracebacks in log results; "the cause must be active when the alert fires" | 10/10 |
| repeat3 | no changes, every scenario 3 times | 29/30 |

Every fix came from reading failed runs one by one. One of them was a bug in the Loki tool that only the evals exposed: it kept only the last 5 traceback lines.

The full results are in [`evals/results/20261210-152543-study.md`](evals/results/20261210-152543-study.md).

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
uv run python -m evals.runner --split held_out --setups full no_judge single_agent --label compare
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
- With 3 services the sandbox is too small to show an advantage for parallel specialists; a single agent matched them (see the comparison study).
- The agents don't think of reading the database's own logs, so lock contention went undiagnosed in every run.
- Signals from one eval incident can leak into the next (90-second cooldown); fixed only by running scenarios further apart.
- Small samples: 20 runs per setup per split. Differences of 2–3 runs are noise.
- The held-out scenarios were written by the same author (Claude) as the prompts, though before any agent ran on them.
- The Judge's decision to ask for more is the model's call. It sometimes accepts while evidence for a side claim was rejected, and says so in the report.
- The full study (20 scenarios × 3 setups × 2 runs) takes about 3 hours, because of the cooldowns, and cost $8.
- No auth, so it's for local use only.

See [PLAN.md](PLAN.md) for the build plan and phases.
