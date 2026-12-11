# Incident Root-Cause Investigator — Build Plan

An AI on-call engineer. When an alert fires, a LangGraph team of agents investigates logs, metrics and deploys in parallel, a Judge verifies the evidence, and a Reporter writes the RCA. Accuracy is scored against injected faults with known root causes.

Scope decisions: Claude models, small web UI, logs + metrics only (traces later).

---

## 1. Tech stack

| Area | Choice | Why |
|---|---|---|
| Agents | LangGraph + `langchain-anthropic` | Fan-out (Send API), loops, checkpointing |
| Models | Sonnet 5.5 for Planner/Judge/Reporter, Haiku 5.5 for Workers | Quality where it matters, cheaper on tool loops. Configurable via env |
| API | FastAPI, async, SSE | |
| Storage | Postgres (LangGraph `AsyncPostgresSaver` + `investigations` table) | Its own `rca-db` container, apart from the sandbox (D38) |
| Sandbox services | 3 independent FastAPI services, each with its own Dockerfile + shared `sandbox/common` lib | Real microservice boundaries (see D11) |
| Telemetry | Prometheus (metrics), Loki (logs), Grafana (optional, for viewing) | Real query APIs (PromQL / LogQL) |
| UI | React + Vite + Tailwind, single page | Live agent timeline for the demo |
| Infra | Docker Compose, pytest, GitHub Actions, `uv` | |
| LLM tracing | Langfuse (Phase 6) | Cost/latency per agent |

---

## 2. Repo structure

```
.
├── sandbox/
│   ├── services/
│   │   ├── gateway/        # routing, timeouts, calls orders
│   │   ├── orders/         # owns Postgres, calls payments
│   │   └── payments/       # simulated external payment provider
│   ├── common/             # shared: JSON logging -> Loki, metrics, chaos flags
│   ├── loadgen/            # async traffic generator
│   └── deploys/            # fake deploy log + diffs (JSON)
├── investigator/
│   ├── graph/              # state.py, planner.py, workers.py, judge.py, reporter.py, build.py
│   ├── tools/              # loki.py, prometheus.py, deploys.py, topology.py
│   ├── api/                # FastAPI app, routes, SSE, run manager
│   └── config.py
├── evals/
│   ├── scenarios/*.yaml    # fault + ground truth
│   ├── runner.py           # inject -> wait -> investigate -> score
│   └── results/
├── ui/                     # React app
├── infra/                  # prometheus.yml, loki config, grafana provisioning
├── tests/
├── docker-compose.yml
└── README.md
```

---

## 3. Sandbox ("the patient")

- **Topology:** `gateway → orders → payments`, `orders → Postgres`. Static `sandbox/topology.json` that the agents can read (JSON so no YAML dependency, D24).
- **Metrics** (`prometheus_client`): request count/latency histograms by route + status, DB pool in-use, downstream call latency, plus built-in `process_resident_memory_bytes`.
- **Logs:** structured JSON pushed to Loki with labels `service`, `level`. Include `trace_id`-style request IDs so agents can correlate across services.
- **Load generator:** steady traffic with some randomness.
- **Deploy log:** `deploys/` records `{id, service, version, time, diff}`. "Deploy" scenarios add a record **and** switch on the matching fault, so the cause looks real.

### Fault scenarios
| # | Scenario | Root cause the agents should find |
|---|---|---|
| 1 | Bad deploy in payments (new version throws on a field) | payments deploy vX.Y |
| 2 | DB connection pool exhaustion in orders | orders → Postgres pool |
| 3 | Slow downstream: payments latency +2s | payments latency → gateway timeouts |
| 4 | Memory leak in orders | orders memory growth |
| 5 | Bad config change (wrong feature flag / URL) | config change in service X |
| 6 | Postgres down | database |
| 7–10 | Variants + **red herrings** (noisy unrelated warnings, harmless deploy just before the incident) | Tests that the agents don't jump to conclusions |

Goal: 3 scenarios for the MVP, 10+ by Phase 3, 20 (variants) by the end.
Implemented in Phase 3: the 10 scenarios in `evals/scenarios/` (D31). Postgres-down covers #6; #5 became a gateway timeout config rollout.

---

## 4. Agent graph

```
alert ─► Planner ──Send()──► [LogsAgent, MetricsAgent, DeployAgent] (parallel)
              ▲                          │
              │                          ▼
              └──── needs_more ◄──── Judge ──── accepted ──► Reporter ─► RCA
                   (max 2 loops)
```

As built (D30): `needs_more` sends the Judge's follow-up tasks straight to the workers, not back through the Planner.

### State (Pydantic / TypedDict)
- `alert`, `time_window`
- `hypotheses: list[Hypothesis]`
- `tasks: list[Task]`, the planner's work items for each worker
- `findings: Annotated[list[Finding], add]`, the reducer merges parallel results
- `verdicts: list[Verdict]`, `iteration: int`, `report: RCAReport | None`

### Nodes
- **Planner:** reads the alert + topology, writes hypotheses, assigns one task per worker. On later loops it gets the Judge's feedback.
- **Workers:** ReAct-style agents with tools and a structured `Finding` output: `claim`, `confidence`, `evidence: [{tool, query, snippet}]`.
  - Logs: `loki_query(logql, start, end, limit)`
  - Metrics: `prom_query_range(promql, start, end, step)`, `list_metrics(service)`
  - Deploy: `list_deploys(since)`, `get_deploy_diff(id)`
  - Each has a max tool-call limit, a timeout, and retries with backoff. If one fails it returns `status=failed` and doesn't stop the run.
- **Judge** (the key differentiator) works in two layers:
  1. **Deterministic check:** re-runs each cited query and confirms the snippet or value actually exists. Hallucinated evidence is rejected by code, not by an LLM.
  2. **LLM review:** does the evidence support the claim? Do the findings agree? Are there competing hypotheses? Then it either returns `accept` or sends targeted follow-up tasks.
- **Reporter:** an `RCAReport` with root cause (service + category), summary, timeline, evidence list, confidence, suggested fix.

---

## 5. API

- `POST /investigations` (body: alert, or `scenario_id`) → `{id}`, runs as a background asyncio task
  - As built (D38): alert + optional `fired_at` only; scenario injection is decided in Phase 5.
- `GET /investigations/{id}` → status, findings, report
- `GET /investigations/{id}/events` → SSE stream: `planner.started`, `worker.tool_call`, `finding`, `judge.verdict`, `report`
  - As built (D36): `status`, `planner.hypotheses`, `worker.tool_call`, `worker.finding`, `judge.verdict`, `report`; replayed from Postgres, resumable with `Last-Event-ID`.
- `GET /investigations` → history
- Graph state is checkpointed to Postgres, so a run can be resumed after a crash.

## 6. UI (one page)
- Left: pick a scenario and inject it, or paste an alert, then "Investigate"
  - As built (D39): injection goes through a separate lab API (`evals/lab.py`, :8090), never the investigator.
- Center: live timeline of agent events (each worker in its own lane; tool calls are expandable)
- Right: final RCA report (markdown) + evidence links
  - As built (D40): the report is rendered from the typed `RCAReport` (no markdown step); log and metric evidence links to Grafana Explore, and shows whether the Judge verified it.
- Footer: tokens, cost, duration

## 7. Evals
- `scenarios/*.yaml`: `fault`, `params`, `warmup_seconds`, `ground_truth: {service, category, keywords}`
- Runner: reset sandbox → inject → wait for signal → investigate → score
- Scoring: exact match on `service` + `category`, LLM-graded match on explanation, hallucinated-evidence count (from the Judge), duration, cost
- Output: `results/<date>.json` + markdown table. The headline numbers go in the README.
- CI: unit tests with a fake LLM on every push; the eval smoke test (2 scenarios) is a manual `workflow_dispatch`.

---

## Progress
- [x] Phase 0: Setup (repo: github.com/DvirUliel/incident-rca-agents, private)
- [x] Phase 1: Sandbox (3 scenarios verified live; see docs/learning/phase-1.md)
- [x] Phase 2: Agent MVP (3/3 scenarios correct live; see docs/learning/phase-2.md)
- [x] Phase 3: Judge + evals (10 scenarios: baseline 7/10 → 10/10 after fixes, then 29/30 over 3 repeats; see docs/learning/phase-3.md)
- [x] Phase 4: API (background runs, SSE from a saved event log, Postgres checkpointing with crash resume verified live; see docs/learning/phase-4.md)
- [x] Phase 5: UI (lab API, animated agent diagram with replay, tabbed report, typed API client, CI; 4 live runs correct; see docs/learning/phase-5.md)
- [x] Phase 6: Polish (Langfuse tracing, integration tests in CI, README with results and a deployment write-up; more scenarios and a public deploy skipped by choice; see docs/learning/phase-6.md)
- [x] Phase 7: Comparison study (does the design earn its cost?): held-out full 16/20, no Judge 17/20, single agent 18/20 (D47); hard set 15/15 for every setup (D48); `postgres-down` full 6/6, single agent 1/6 (D49)
  - Setups on the same injected incident: A full (Planner, 3 workers, Judge with evidence check, Reporter), B no Judge (findings go straight to the Reporter), C single agent (one Sonnet agent with all tools, same tool-call budget).
  - 10 new held-out scenarios (D46), each with a different alert (order lookup errors/latency, traffic drop, service down, DB pool wait...), not only checkout 5xx. Written before any agent ran on them.
  - Prompts frozen (tagged commit) before any held-out run; any later prompt change is reported and makes those numbers a training score.
  - One injection per scenario, all setups run against it with the same alert time.
  - Budget: $10 API credits in total. Pilot ~$0.5, 20 scenarios x 3 setups ~$4, second held-out repeat ~$2, the rest kept for overruns.
  - Output: per-setup accuracy, explanation, cost, time and rejected evidence, split into tuned vs held-out; a write-up with the honest limits (small n).
- [x] Phase 8: Public replay demo ($0 hosting)
  - A static site (D50) that replays recorded runs and shows the studies' results; no server, no LLM calls and no API key in the deployment. Cloudflare Pages, deployed from the `production` branch. Live at https://incident-rca-agents.pages.dev.
  - The lab API and live investigations stay local. CI runs on every pull request; Cloudflare deploys when `production` changes.

## 8. Phases & time estimate

Assumes about 3–4 focused hours/day, building with Claude Code.

| Phase | Deliverable | Estimate |
|---|---|---|
| 0. Setup | Repo, uv, compose skeleton, config, lint/test tooling | 0.5 day |
| 1. Sandbox | 3 independent services (own Dockerfiles), Postgres, Prometheus, Loki, loadgen, chaos flags, deploy log, 3 scenarios visible in Grafana | 2.5 days |
| 2. Agent MVP (CLI) | Tools + Planner → 3 parallel workers → Reporter; `python -m investigator "alert..."` works on 3 scenarios | 2–3 days |
| 3. Judge + evals | Deterministic + LLM Judge, feedback loop, eval runner, 10 scenarios, first accuracy numbers, prompt tuning | 2–3 days |
| 4. API | FastAPI, background runs, SSE events, Postgres checkpointing, retries/timeouts, tests | 1.5 days |
| 5. UI | Live timeline + report page. From here on: feature branches + pull requests, with a GitHub Actions check (lint, types, fast tests) on every PR | 1.5–2 days |
| 6. Polish | Langfuse, cost tracking, 20 scenarios, CI, README with diagram + results table + demo GIF | 1.5–2 days |
| **Total** | | **≈ 11.5–14.5 working days (~3 weeks part-time)** |

**Biggest risk:** tuning accuracy in Phase 3. Getting from about 60% to 80%+ can take more time than planned. Mitigations: give agents good query templates, write a clear Judge rubric, and look at failed runs one by one.

**Fastest path to something showable:** after Phase 2 (about 5 days) you already have a working demo in the CLI.

### Agreed for Phase 6 (optional, decided then because it costs money)
One public demo environment deployed from `main` by GitHub Actions: API + sandbox on a container host or small VM, UI on Vercel, secrets in GitHub Environments. Needs authentication, rate limiting and a spending cap first. Trunk-based (no per-environment branches); a separate staging environment isn't worth it while the only target is the sandbox. Write up how staging/production would work in a real deployment.

### Later (not in scope now)
Traces (OpenTelemetry + Jaeger), Alertmanager webhook that starts investigations automatically, human approval of the suggested fix, Slack output.
