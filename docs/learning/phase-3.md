# Phase 3: Judge + evals

## What we built
```
alert + fired_at ─► Planner ─Send×3─► workers ─► Judge ──accept──────────────► Reporter ─► RCA
                                         ▲         │ 1. re-run every cited query (code)
                                         │         │ 2. review the verified findings (Sonnet)
                                         └─Send────┘ needs_more: only the workers named, max 2 rounds
```
- **The Judge** (`investigator/graph/judge.py`, `verify.py`): checks every evidence item by re-running the exact call the worker made and looking for the snippet, then an LLM reviews the verified findings and either accepts or sends targeted follow-ups. The Reporter only sees verified evidence.
- **The feedback loop** (`routing.py`, `after_judge`, which you wrote): follow-ups go straight to the workers, capped at 2 rounds.
- **Seven new fault scenarios** in the sandbox, ten in total, including red herrings and a fault in the alerting service itself (`sandbox_chaos/scenarios.py`, `control.py`).
- **An eval harness** (`evals/`): scenarios with known answers, a runner that injects each fault and investigates it, exact-match scoring plus an LLM-graded explanation, and a markdown report.
- **Fixes driven by the evals:** the alert's start time anchors every query window; one `list_metrics` call covers all services; tracebacks keep the frames that say what failed; the Judge knows that the cause must be active when the alert fires.

## How to run
```bash
docker compose up -d --build --wait
uv run python -m evals.runner                          # all 10 scenarios, ~40 min, ~$0.80
uv run python -m evals.runner --only postgres-down     # one scenario
uv run python -m evals.runner --repeat 3 --label v2    # measure run-to-run variance
uv run python -m investigator "High 5xx error rate on gateway POST /checkout" --firing-for 2
```
Results are in `evals/results/<time>-<label>.md`; the full JSON next to it is gitignored.

## Results: three runs, one change set each

| Run | What changed | Correct root cause | Correct explanation | Mean cost | Mean time |
|---|---|---|---|---|---|
| `baseline` | Judge + evals, Phase 2 prompts | 7/10 | 5/10 | $0.085 | 59s |
| `alert-window` | alert start time + default windows, one `list_metrics` call, prompt fixes | 8/10 | 8/10 | $0.074 | 47s |
| `traceback-timing` | tracebacks keep library frames; "cause must be active at the alert" | **10/10** | **10/10** | $0.079 | 49s |
| `repeat3` | nothing: same code (commit `a2d59b3`), every scenario 3 times | **29/30** | **28/30** | $0.076 | 49s |

**What each failure taught us** (every fix came from reading failed runs one by one):
1. Baseline: all 3 failures blamed *earlier* incidents. Agents queried 60-180 minute windows and found leftovers from scenarios run minutes before. → anchor everything to the alert's start time.
2. `postgres-down`: agents saw `socket.gaierror` and couldn't say which host failed. The traceback said so (`asyncpg/connect_utils.py`), but the Loki tool kept only the last 5 lines, which in async code are socket plumbing. → a tool bug from Phase 2 that only an eval could find.
3. `slow-payment-provider-mild`: the agents found database errors, noted they had *ended before the alert*, and the Judge still chose them. → the Judge's rule: the cause must be active when the alert fires.

**How much to trust 10/10:** a single run was not enough, so we repeated every scenario 3 times on the committed code: **29/30 (97%)**, with explanations 28/30. The two misses:
- `postgres-down`, run 2: the system blamed **orders** with "DNS resolution fails for the database". The evidence was right: when Docker stops a container, its hostname disappears, so orders sees `socket.gaierror: Name or service not known`, not "connection refused". The agents reported the symptom accurately but didn't make the jump "the host can't be resolved, so the database is probably down", and the Reporter refused to state a mechanism no finding stated (which is the rule we gave it). 1 of 3 runs, so this is the least stable scenario.
- `db-pool-exhaustion`, run 3: root cause correct, explanation marked wrong. The slow-query evidence that explains *why* the pool filled was rejected (paraphrased snippets), so the report honestly said "why is not established". That's the "notes in the snippet" backlog item costing a real result.

What 29/30 still doesn't prove: the prompts were tuned on these same 10 scenarios, so it's partly a training score. The next honest step is new scenario variants never used for tuning (the plan's 20 by Phase 6) as a held-out test set. Runs vary: the same scenario took 1-2 Judge rounds and $0.05-0.11 across attempts.

## Read the code in this order
1. `investigator/graph/state.py`: `ToolRecord`, `EvidenceCheck`, `JudgeReview`, `fired_at`, `judge_rounds`
2. `investigator/graph/toolbox.py`: `query_arg`, `snippet_match`, `default_minutes`
3. `investigator/graph/verify.py`: the deterministic check
4. `investigator/graph/judge.py` and `prompts/judge.py`, then `render.py`
5. `investigator/graph/routing.py` (your `after_judge`) and `build.py`
6. `sandbox/chaos/sandbox_chaos/scenarios.py` and `control.py`; `sandbox/common/sandbox_common/chaos.py`
7. `evals/scenarios/*.toml`, `evals/scenario.py`, `evals/scoring.py`, `evals/runner.py`, `evals/report.py`
8. `investigator/run.py`: one investigation, shared by the CLI and the evals
9. Tests: `test_verify.py`, `test_routing.py`, `test_graph.py` (loop and cap), `test_toolbox.py`, `tests/evals/`, `tests/investigator/test_boundaries.py`
10. `docs/learning/decisions.md` D29-D34

## Key concepts

**Evals vs. unit tests.** A unit test checks deterministic code: same input, same output, pass or fail. An LLM system gives different answers to the same input, so we run it on scenarios with known answers and measure a rate. That number is what turns "I think this prompt is better" into "this change took us from 7/10 to 8/10".

**Deterministic checks before LLM judgment.** If code can verify something (does this text exist in the result?), code should. An LLM judge is for what code can't decide (does the evidence support the claim?). Code can't be talked into accepting a plausible quote.

**Conditional edges that return `Send`s make loops.** `after_judge` returns either a node name or a list of `Send`s back to `worker`. That is the whole loop. The cap lives in that function, not in a prompt, so the loop always ends.

**Routing functions read state; nodes write it.** The Judge node increments `judge_rounds`; `after_judge` only reads it. That keeps the routing a pure function, tested with a plain dict.

**Measure the measurement.** The first smoke run rejected 11/26 evidence items. Checking them showed 9 were the verifier's fault (agents quoted the JSON they saw, the verifier searched only values). If we hadn't checked, the baseline would have claimed agents hallucinate a lot.

**Context windows in time, not just tokens.** Most failures came from the agents looking at the wrong *time range*. Real alerts carry a start time; using it is as important as any prompt.

## Weak spots and backlog
- **Overfitting:** tuned and scored on the same 10 scenarios. Repeats done (29/30); held-out scenarios still needed.
- **`postgres-down` is the least stable scenario** (2/3): the DNS error is a correct but indirect signal. Possible fixes, each to be measured: a topology hint that orders' database host is `postgres`, or a worker rule to name the host that failed.
- **Rejected ≠ hallucinated.** In the last run, 22/176 evidence items were rejected: 5 cited calls that never ran, about 15 were real lines paraphrased or annotated inside the quote ("... (ts 11:14:26; newest order...)"), and at least 1 was a **verifier false negative**: Loki's newest-N lines changed between the worker's call and the Judge's re-run because of ingestion lag. Fixes to try, each with a full eval run: "notes go in the claim, not the snippet"; re-run log queries with a larger limit for verification.
- **Haiku ignores soft defaults:** workers still pass `minutes=30-60` sometimes. The Judge rule now catches the consequence; a harder limit would be the next step if it regresses.
- **The numbers mode for metrics** is a heuristic (D29).
- **Python's allocator keeps leaked memory** after reset, so orders' RSS stays about 20MB higher after the leak scenario.
- **`postgres-down` stops the shared Postgres**, which Phase 4 will also use to store investigations.

## Interview questions

1. **How do you know your agent system works?**
   Evals: 10 injected faults with known root causes, scored by exact match on service and category, plus an LLM-graded explanation, rejected evidence, cost and time. The baseline was 7/10; reading each failed run led to three changes, measured one set at a time, reaching 10/10. Because one run is noisy, I repeated each scenario 3 times on the committed code: 29/30. I'd also say what that doesn't prove: it was tuned on the same set, so the next step is held-out scenarios.

2. **How do you stop the agents from making up evidence?**
   Every claim must cite `{tool, query, snippet}`. The Judge re-runs the exact recorded call (same arguments, same time anchor) and checks that the snippet is in the result, in code. A query the worker never ran is rejected outright. Only verified evidence reaches the Reporter, and its prompt forbids mechanisms no finding states.

3. **Why not let an LLM judge the evidence?**
   An LLM can be convinced by a plausible-looking quote. Whether a string exists in a result is a fact that code can check exactly and cheaply. The LLM is used for the part code can't do: whether the verified evidence supports the claim, and what's missing.

4. **How does the feedback loop end?**
   `after_judge` goes to the Reporter when the Judge accepts, when it gives no follow-ups, or when `judge_rounds > judge_max_iterations`. The cap is in code, so even a Judge that always asks for more stops after 2 follow-up rounds. A test with a Judge that always says `needs_more` proves it.

5. **What was the most useful thing the evals found?**
   A tool bug from Phase 2. To save tokens, the Loki tool kept the last 5 traceback lines. In async Python those are socket internals, and the frame naming the database driver was cut, so the agents couldn't tell the database was down. No prompt can recover information a tool throws away, and unit tests missed it because their fixture had a synchronous traceback.

6. **Why did accuracy depend so much on time windows?**
   Logs and metrics keep history, so a wide window mixes the current incident with earlier ones. In back-to-back evals, agents blamed leftovers from previous scenarios. Real alerts carry a start time; anchoring queries to it and telling the agents that a cause must be active when the alert fires fixed three of the failures.

7. **How did you make the evals trustworthy?**
   Each scenario is checked live first, with the signal visible in Prometheus and Loki without any LLM. The runner resets and cools down between scenarios. Results record the settings and cost. Ground truth can't leak to the agents, which a test enforces by scanning `investigator/` imports. And the verifier itself was checked by reading every rejection, which found and fixed false rejections.

8. **What are the trade-offs of the Judge?**
   It adds a Sonnet call per round, plus about 20s and $0.02 when it asks for follow-ups. It also adds backend queries for re-runs (cached per call). Re-running assumes the data hasn't changed, and ingestion lag breaks that occasionally. And it verifies that evidence is real, not that the reasoning is right; that part is the LLM review, which can still be wrong.

## Limitations
- Ten scenarios, tuned on the same set: even 29/30 over 3 repeats has wide error bars and is partly a training score.
- The explanation grader is itself an LLM and can be wrong; it's a secondary number.
- The evals give the investigation a start time 30s after the injection, slightly cleaner than a real alert's.
- One run takes about 40 minutes because of the cooldowns; that's the cost of runs that don't leak into each other.
