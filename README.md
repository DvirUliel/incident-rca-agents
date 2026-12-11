# incident-rca-agents

A multi-agent system that investigates production alerts and writes a root-cause analysis. It's built with LangGraph, Claude, FastAPI and React.

You give it an alert like "High 5xx error rate on gateway POST /checkout". A Planner splits the work between three specialist agents (Logs, Metrics, Deploy), which query Loki, Prometheus and a deploy history in parallel. A Judge re-runs every query they cite to check the evidence is real, and can send agents back for more. A Reporter writes the RCA.

Accuracy is measured, not assumed: a sandbox of microservices has 25 fault scenarios with known root causes, and an eval runner scores the agents against them.

**Results:** the right root cause in 16 of 20 runs on held-out scenarios the prompts were never tuned on, and 15 of 15 on scenarios built with decoys. About $0.07 and 40 seconds per investigation. Three studies then compared the multi-agent design with a single agent that has the same tools:
- **When the answer is a query or two away, one agent is enough.** It matched the multi-agent design and was 2–4× faster. Cost depends on the Judge: without it, the multi-agent design cost about half as much, because its workers run on a cheaper model; with it, about the same in Study 1 and 30% less in Study 2.
- **When the obvious answer is wrong, multi-agent wins.** With Postgres down, the errors show up in orders. The single agent stopped after 3–4 queries and blamed orders in 5 of 6 runs. The parallel specialists searched wider, found Postgres shutting down, and got it right in 6 of 6.

The [results](#results) explain how each study was run, what it showed, and its weak spots.

**[Replay demo](https://incident-rca-agents.pages.dev):** a static site replays 53 recorded investigations side by side and shows the studies' results. It has no server and calls no model, so it needs no API key. See [Replay demo](#replay-demo).

## How it works

<p align="center">
  <img src="docs/how-it-works.svg" alt="An alert goes to the Planner, which gives a task each to three workers running in parallel: Logs (LogQL on Loki), Metrics (PromQL on Prometheus) and Deploy (deploy history and diffs). Their findings go to the Judge, which re-runs every cited query and either sends the workers back for more, at most 2 rounds, or accepts and passes to the Reporter." width="100%">
</p>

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
| `evals/` | 25 scenarios with ground truth (10 tuned, 10 held-out, 5 hard), the eval runner, scoring, the comparison setups' evidence audit, and the lab API the UI uses to inject faults |
| `ui/` | React + TypeScript UI: inject a fault, watch the agents work on an animated diagram, read the report, replay past runs |
| `docs/learning/` | Decision log (49 decisions with options and trade-offs), library notes, and notes per build phase |

## Results

Each scenario injects a real fault into the running sandbox, waits for symptoms, and lets the agents investigate. The service and category must match the known answer exactly. A separate model grades whether the explanation matches the real mechanism.

There are three sets of scenarios:
- **Tuned (10):** used while improving the prompts, so their score is partly a training score.
- **Held-out (10):** written and checked in the sandbox before any agent ran on them, with the prompts frozen at the `study-freeze` tag. Each fires a different alert: lookup latency, a checkout drop with no 5xx, a saturated DB pool, payment charges dropping to zero, and more. In 4 of the 10, the latest deploy is not the cause.
- **Hard (5):** built so the first plausible story is wrong. There are several deploys at once, harmless errors that outnumber the real ones, or a second anomaly starting at the same moment (D48).

**Does the multi-agent design earn its cost?** Three setups are compared (D44):
- **Full:** Planner → Logs, Metrics and Deploy agents in parallel (Haiku) → Judge → Reporter (Sonnet).
- **No Judge:** the same, without the Judge.
- **Single agent:** one Sonnet agent with every tool and the three workers' combined budget, then the same Reporter.

In every study, all setups investigate the same injected incident at once, with the same alert time. Differences then come from the design, not from a different incident.

### Study 1: tuned and held-out scenarios

2 runs per scenario per setup (commit `c5e3e81`, Dec 10).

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
- **A possible gap on one scenario.** On `postgres-down`, full got 2/2 and the single agent 0/2 (0/3 with the pilot): it blamed orders, where the errors show up. Two runs could be luck, so Study 3 tested it again. Leftover signals from the previous incident also misled No Judge (below); full answered those runs correctly. It's not a sure thing: in one run the Judge agreed with blaming a decoy deploy.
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

Full results: [`evals/results/20261210-152543-study.md`](evals/results/20261210-152543-study.md).

### Study 2: hard scenarios with decoys

Study 1 couldn't tell the setups apart, so I built 5 scenarios meant to trip up an agent that stops at its first plausible story (D48). They were checked live before any agent ran, frozen at the `study2-freeze` tag, and run 3 times per setup. The cooldown between incidents went from 90 to 300 seconds, so the Study 1 leak couldn't happen again.

| Scenario (alert) | The decoy | The real cause |
|---|---|---|
| release-train-amount-units (half of orders fail) | 3 deploys at once; the newest is in payments, where the errors are | orders 3.11.0 sends amounts in cents |
| duplicate-charge-calls (provider errors) | looks like a provider outage; a payments SDK upgrade lands too | orders 3.12.0 calls payments twice, past the provider's rate limit |
| provider-slow-with-slow-queries (504s) | an orders query slows at the same moment | the provider slowed to about 2s |
| provider-errors-in-noise (5xx rate) | harmless analytics errors in orders, 5× more than the real errors | the provider fails 20% of charges |
| payments-connection-per-charge (latency) | the provider latency metric looks healthy; an orders deploy lands too | payments 1.6.1 opens a new connection per charge |

| Hard set, 15 runs each | Full | No Judge | Single agent |
|---|---|---|---|
| **Root cause correct** | **15/15** | **15/15** | **15/15** |
| Mean cost | $0.065 | $0.045 | $0.094 |
| Mean time | 41s | 31s | 15s |
| Cited evidence / rejected on re-run | 262 / 9 | 221 / 10 | 46 / 0 |

**What it showed:**
- **The decoys didn't work on any setup.** In every scenario the decisive clue was one or two queries away: three had the bug in a deploy diff, two had one clear metric. A strong model checks the diffs and the metric before answering. The scenarios were hard for a careless reader, not for a careful one.
- **The multi-agent design was cheaper at the same accuracy:** $0.065 per run with the Judge and $0.045 without, against $0.094 for the single agent. Its workers run on Haiku, and only planning, judging and writing use Sonnet. The single agent uses Sonnet for everything. (In Study 1 the full design and the single agent cost about the same.)
- **It wasn't designed well, and I'd do it differently.** I should have screened each scenario cheaply with the single agent alone, and only run all three setups on the ones it failed. The full run cost about $3 to learn that the set was too easy.

Full results: [`evals/results/20261211-102351-study2.md`](evals/results/20261211-102351-study2.md).

### Study 3: is the `postgres-down` gap real?

Study 1's only gap between the designs was 2 runs against 2. Study 3 ran the same scenario 4 more times with Full and Single agent, on fresh incidents, with no change to the system or prompts (D49).

| `postgres-down` | Full | Single agent |
|---|---|---|
| Study 1 | 2/2 | 0/2 |
| Study 3 | 4/4 | 1/4 |
| **Total** | **6/6** | **1/6** |
| Tool calls per run | 11–22 | 3–4 |
| Mean time | 43s | 11s |

Getting 6/6 against 1/6 by chance has about a 1% probability (Fisher's exact test, one-sided p ≈ 0.008).

**Why the single agent loses:** it finds one error in orders, "cannot resolve the postgres hostname", and writes the report after 3–4 of its 18 allowed calls. Its reports even say why that happens "is unclear", and they blame orders. The three specialists search logs, metrics and deploys at the same time and find the line that settles it, "the database system is shutting down": Postgres itself went down. The Judge sent the workers back once in 6 runs. In the other 5 the specialists already had the answer, so **the win comes mainly from breadth, not from the Judge.**

**Caveats:** it's one scenario. I chose it after seeing Study 1's results, which is why Study 3 used fresh runs. It is also one of the tuned scenarios.

Full results: [`evals/results/20261211-145600-study3-postgres.md`](evals/results/20261211-145600-study3-postgres.md).

### What the three studies say together

- **Use one agent by default.** On 24 of the 25 scenarios, one strong agent did at least as well as the multi-agent design and was 2–4× faster.
- **Use multi-agent where the first plausible answer is likely wrong** and being wrong is costly. Parallel specialists don't stop at the first story, and the one time that mattered (Postgres down, errors in orders) it was the difference between 6/6 and 1/6.
- **Multi-agent can also be the cheaper option.** Cheap workers plus a strong planner cost about half of one strong agent without the Judge. With the Judge it cost about the same in Study 1 and 30% less in Study 2. Either way it answers 2–4× slower.
- **The limit of this test system:** with 3 services the evidence is rarely far away. A bigger system with more services and noisier telemetry is where these results would need checking.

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

**Evals** (real API, about $0.08 per setup per scenario, and about 7 minutes per scenario including the 5-minute cooldown):
```bash
uv run python -m evals.runner --only postgres-down --repeat 3 --label my-run
uv run python -m evals.runner --split held_out --setups full no_judge single_agent --label compare
uv run python -m evals.runner --split hard --setups full single_agent   # the decoy scenarios
```

**Replay demo** (no API key, no Docker):
```bash
cd ui && npm install && npm run dev:demo  # http://localhost:5173, the static demo
npm run build:demo                        # the files Cloudflare Pages serves, in ui/dist
uv run python -m evals.demo               # re-export the recorded runs after a new study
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

## Replay demo

**Live at https://incident-rca-agents.pages.dev**

The public demo ([D50](docs/learning/decisions.md)) is a static site: recorded runs exported as JSON and replayed by the same React components the live UI uses.

- **Overview** explains the system and the study, with one button into the decisive incident.
- **Incidents** lists every replayable incident. One incident replays every setup on one clock, so you can watch the team and the single agent work on the same fault; one run shows the full detail.
- **Results** has the findings and the scores of all three studies.

`evals/demo.py` writes the files. It exports only the listed studies, and it checks every file for key formats and for the actual key values in `.env` before writing any. `npm run build:demo` builds only the demo app, so the public bundle contains no code that calls the API. Cloudflare Pages deploys it from the `production` branch; `main` is for development.

## Deploying the live system (not done)

The demo only replays. Running live investigations publicly would need:

- **Where it would run:** the API, sandbox and observability stack on one small VM or container host, with managed Postgres. The lab API would not be public.
- **Before opening it up:** login, a rate limit per user, a daily spending cap on the Anthropic key, and the investigation concurrency limit (already in the API) kept low.
- **Releases:** CI on every pull request (already in place) and deploys by GitHub Actions. Secrets would live in GitHub Environments, never in the repo.
- **In a real company:** the sandbox would be replaced by the company's own Loki, Prometheus and CI/CD history, with read-only credentials. Alerts would arrive from Alertmanager webhooks instead of a form. Traces would go to a self-hosted Langfuse, so prompts and logs stay inside. A staging environment would run the eval suite before each release.

## Limitations

- The fault types are the ones in the sandbox. Real incidents with several causes at once, or with missing telemetry, aren't covered.
- With 3 services the sandbox is small. The multi-agent design beat one agent on only 1 of 25 scenarios, and how the results carry over to a bigger system is untested.
- That one win (Study 3) is a single scenario, chosen after seeing Study 1's results, and it's a tuned scenario.
- The hard scenarios turned out easy for a careful model: every decisive clue was one or two queries away.
- The agents don't think of reading the database's own logs, so lock contention went undiagnosed in every run.
- Signals from one eval incident leaked into the next in Study 1 (90-second cooldown). Studies 2 and 3 used 300 seconds, longer than the agents look back.
- Small samples: 20 runs per setup per split in Study 1, 15 in Study 2. Differences of 2–3 runs are noise.
- The held-out and hard scenarios were written by the same author (Claude) as the prompts, though before any agent ran on them.
- The Judge's decision to ask for more is the model's call. It sometimes accepts while evidence for a side claim was rejected, and says so in the report.
- The three studies took about 6 hours in total, mostly cooldowns, and cost about $12.60 in API credit.
- No auth, so live investigations are for local use only. The public demo only replays recordings.
- The demo shows recordings of Studies 2 and 3 only; Study 1 didn't record timelines, so it appears as scores.

See [PLAN.md](PLAN.md) for the build plan and phases.
