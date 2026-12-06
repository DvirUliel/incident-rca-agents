# Phase 2: Agent MVP

## What we built
A LangGraph multi-agent investigator, run from the CLI:

```
alert ─► Planner (Sonnet) ──Send()──► Logs │ Metrics │ Deploy workers (Haiku, in parallel)
                                                   │ findings (reducer appends)
                                                   ▼
                                           Reporter (Sonnet) ─► RCAReport
```

- **Tools** (`investigator/tools/`): plain functions that return compact Pydantic results: `loki_query`, `prom_query_range`, `list_metrics`, `list_deploys`, `get_deploy_diff`, `get_topology`.
- **Graph** (`investigator/graph/`): state, prompts, Planner, worker ReAct loop, Reporter, wiring.
- **CLI** (`investigator/__main__.py`): streams tool calls and findings live, prints the RCA and the run's cost.

## How to run
```bash
docker compose up -d --build --wait
uv run chaos inject bad-deploy-payments && sleep 45
uv run python -m investigator "High 5xx error rate on gateway POST /checkout"
uv run python -m investigator "..." --json     # machine-readable, for evals
uv run chaos reset
```
Needs `ANTHROPIC_API_KEY` in `.env`. Tests never call the API: `uv run pytest`.

## Read the code in this order
1. `investigator/tools/errors.py`, then `deploys.py`, `loki.py`, `prometheus.py`: the tool pattern (call backend → compact → typed result)
2. `investigator/graph/state.py`: every model the agents exchange, and the state with reducers
3. `investigator/graph/toolbox.py`: how plain tools become LLM tools (name, description, args schema)
4. `investigator/graph/prompts/`: what each agent is told
5. `investigator/graph/llm.py`: `ChatAnthropic` setup and `structured()` (why `json_schema`)
6. `investigator/graph/workers.py`: `WorkerRun`, the ReAct loop with budget, retries, timeout
7. `investigator/graph/planner.py`, `reporter.py`, then `build.py`: the graph
8. `investigator/__main__.py`: streaming and cost
9. `tests/investigator/graph/fakes.py`, `test_worker.py`, `test_graph.py`: testing agents without an LLM
10. `docs/learning/decisions.md` D24–D28

## Key concepts

**Agent = LLM in a loop with tools.** The model can't run anything. It *asks* for a tool call, our code runs it and sends back the result, and it repeats until the model submits its answer (ReAct: reason, act, observe).

**Structured output.** Instead of free text, the model must return JSON matching a Pydantic schema (`PlannerOutput`, `RCAReport`), validated by Pydantic. Workers return theirs by calling the `submit_finding` tool.

**State + reducers.** Nodes return *updates*, and LangGraph merges them into the state. `Annotated[list[Finding], operator.add]` means "append", so 3 parallel workers each returning `[finding]` end up as a list of 3.

**Fan-out with `Send`.** `Send("worker", payload)` runs a node with its own input. Returning three of them runs three workers in parallel; the next edge waits for all of them.

**Errors the model can fix vs. errors it can't.** A bad query goes back to the model as a tool error so it retries; an outage is retried with backoff, then fails only that worker.

**Dependency injection for testability.** `Deps` carries the models and tools. Tests pass `ScriptedChatModel`, a fake that follows a script, so we can test budgets, timeouts and failures that a real model would hit only randomly.

## Live results (same alert for all 3: "High 5xx error rate on gateway POST /checkout")

| Scenario | Answer | Confidence | Time | Cost |
|---|---|---|---|---|
| bad-deploy-payments | payments, code_change ✅ | 0.93 | 31.5s | $0.044 |
| db-pool-exhaustion | orders, resource_exhaustion ✅ | 0.65 | 32.2s | $0.047 |
| slow-payment-provider | payments, dependency_latency ✅ | 0.55 | 30.0s | $0.043 |

About 12 LLM calls and ~85K input tokens per run; workers on Haiku cost about a fifth of the total.

## Weaknesses found in the live runs (backlog for Phase 3)
1. **Earlier incidents leak in.** The scenarios ran back to back, and agents searched 30–75 minutes back, so runs 2 and 3 saw errors from the previous scenarios (payments `AttributeError` in run 3, pool exhaustion in run 3). That's why confidence dropped. The Reporter even invented a mechanism to connect them ("connections held while waiting on payments", which orders doesn't do). Fixes: give the alert a start time ("firing since ..."), as real alerts have; steer agents to short windows; cool down between eval scenarios.
2. **The Metrics agent runs out of budget.** It spends 3 of its 6 calls on `list_metrics` (one per service), then can't check payments latency. It returned confidence 0.4 in every run. Fixes: let `list_metrics` take several services, or put the catalog in the prompt.
3. **Wide windows mean coarse data.** A 30-minute window gives 90s steps, so "what changed first" is lost. Same fix as 1.
4. **Wasted calls:** the Deploy agent listed deploys per service and then for all services.
5. **One invalid LogQL** (`... or ...`) wasn't retried because the budget was used up.

These are exactly what Phase 3 is for: evals to measure accuracy, and a Judge to send workers back for missing evidence.

## Interview questions

1. **Why LangGraph and not plain SDK calls?**
   The investigation is a graph with parallel branches and (in Phase 3) a capped loop. LangGraph gives parallel fan-out, reducers for merging results, streaming events and checkpointing. With plain SDK calls I'd write that plumbing myself. For a single linear call, plain SDK calls would be the better choice.

2. **How do the three workers run in parallel, and how are their results combined?**
   The Planner's conditional edge returns three `Send("worker", task)` objects; LangGraph runs them in the same step. Each returns `{"findings": [finding]}`, and the `operator.add` reducer appends them. The Reporter has an edge from `worker`, so it waits for all of them.

3. **What happens if a worker hangs or a backend is down?**
   Each worker runs under `asyncio.timeout`. Transient HTTP errors are retried with exponential backoff. If it still fails, the worker returns `Finding(status="failed")` instead of raising, so the other workers and the Reporter continue. If every worker fails, the Reporter returns an `unknown` report without calling the model.

4. **How do you stop an agent from looping forever or spending too much?**
   A tool-call budget: after 6 calls, only `submit_finding` is bound to the model, and extra parallel calls are answered "not run". Plus the timeout, `max_tokens`, and cost tracking per run.

5. **Why did you write your own agent loop instead of a prebuilt ReAct agent?**
   The guarantees the project depends on (budget, retries, timeout, fixable vs. fatal errors, failed findings) live in that loop. Writing it makes them explicit and unit-testable. The prebuilt agent is less code and a fair choice when those details matter less.

6. **How do you test an LLM system without calling the LLM?**
   A scripted fake chat model that implements the same interface. Tools are tested against responses recorded from the real Loki and Prometheus. That covers routing, failure handling and parsing deterministically, in about 3 seconds. Real-model quality is measured separately with evals.

7. **Why is the model's evidence required to include the exact query?**
   So it can be checked. In Phase 3 the Judge re-runs each cited query and verifies the snippet is really in the result, which catches hallucinated evidence with code, not with another LLM's opinion.

8. **What went wrong in the first live runs?**
   Earlier incidents leaked into later runs through wide time windows, which lowered confidence and led the Reporter to invent a causal link. The Metrics agent also ran out of tool budget. Real alerts carry a start time, so the fix is to pass it and keep windows tight. This is why evals and a Judge come next.

## Known limitations
- `loki_query` supports log queries only, not LogQL metric queries.
- No Judge yet: nothing verifies that evidence snippets are real (Phase 3).
- Relative time windows assume the investigation runs close to the incident.
- Three scenarios only, run once each, so accuracy isn't measured yet (Phase 3 evals).
