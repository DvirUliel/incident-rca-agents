# Phase 7: Comparison study

## What we built
A way to test whether each part of the design earns its cost, and a test set the prompts were never tuned on.

```
runner: for each scenario
  reset → cooldown → inject fault once → wait for symptoms
  ├── investigate(pipeline="full")          Planner → 3 workers → Judge → Reporter
  ├── investigate(pipeline="no_judge")      Planner → 3 workers → Reporter        (all at once,
  └── investigate(pipeline="single_agent")  one agent with every tool → Reporter   same alert time)
  audit evidence for setups without a Judge (re-run every cited query, while the fault is live)
  reset → score each setup against the scenario's ground truth
```

- **Setups** (`investigator/graph/build.py`, D44): one `pipeline` setting picks the graph. The Reporter is the same in every setup, so differences come from the investigation, not the write-up.
- **Evidence audit** (`evals/audit.py`): runs the Judge's deterministic check after the fact for setups without a Judge. It only measures and never changes an answer. A new metric counts report evidence that no verified check backs.
- **Quoting rule** (D45): a snippet must be one unbroken excerpt, with "..." for gaps.
- **10 held-out scenarios** (D46), each with a different alert. They needed new sandbox mechanics: 6 chaos flags, stopping orders or payments, a background job that locks a table, and Postgres lock-wait logging.
- **Prompt freeze:** the tag `study-freeze` marks the commit measured. No prompt change after it.

## How to run
```bash
uv run python -m evals.runner --setups full no_judge single_agent --repeat 2 --label study
uv run python -m evals.runner --split held_out --only orders-table-lock   # one held-out scenario
uv run chaos inject orders-table-lock && uv run chaos reset                # see a fault yourself
```

## Read the code in this order
1. `investigator/config.py`: `Pipeline` and the `pipeline` setting
2. `investigator/graph/build.py`: the three graph shapes
3. `investigator/graph/prompts/workers.py`: the generalist prompt and the quoting rule
4. `investigator/graph/reporter.py` and `prompts/reporter.py`: the "unreviewed" variant
5. `evals/runner.py`: `run_scenario` (one injection, `asyncio.gather`, audit before the reset)
6. `evals/audit.py` and `evals/scoring.py`: the after-the-fact check and the new metric
7. `sandbox/chaos/sandbox_chaos/scenarios.py` (`HELD_OUT`) and `control.py` (stopping services, the DB job, reset order)
8. `evals/scenarios/*.toml`: the `split` field and ground truth
9. `evals/results/20261210-152543-study.md`: the results
10. `docs/learning/decisions.md`: D44–D47

## Key concepts

**Ablation study.** Remove one part at a time and measure what changes. Taking out the Judge tests the Judge. Swapping the Planner and specialists for one agent tests the multi-agent split. Everything else stays the same: the same Reporter, the same tools, the same total tool budget, the same incident.

**Held-out set.** You can't measure a system on the data you tuned it with: the score goes up because you fitted those cases, not because the system got better. The tuned set dropped from 20/20 to 16/20 on held-out: that gap is the training-score effect, and it's exactly why the held-out set exists. Freezing the prompts with a git tag makes the rule checkable.

**Paired comparison.** All setups investigate the same injected incident at the same time. They see the same logs and metrics, so differences come from the setups and not from luck in the incident. It also cut the run time to a third.

**Measuring without changing.** For setups without a Judge, the evidence check runs after the investigation and before the reset, so the queries see the same data. It only counts; it never changes the answer. Otherwise we'd be secretly giving those setups a Judge.

**Small samples.** 20 runs per setup per split. A difference of 2 runs is 10 percentage points, but it's well within noise. The honest reading is "no measurable difference", not "the single agent is better".

## What the study found
| Held-out | Full | No Judge | Single agent |
|---|---|---|---|
| Root cause correct | 16/20 | 17/20 | 18/20 |
| Mean time | 49s | 34s | 13s |
| Mean cost | $0.076 | $0.047 | $0.078 |

1. **One agent matched the multi-agent design**, about 4× faster. The sandbox is small: the evidence is usually a couple of queries away.
2. **The Judge helps when signals mislead** (`postgres-down`: full 2/2, single 0/2), but once it agreed with a decoy deploy.
3. **A shared blind spot:** no setup read Postgres's own logs, so `orders-table-lock` failed in all 6 runs.
4. **A method flaw:** the 90-second cooldown is shorter than how far back the agents look. Leftover signals from the previous incident caused 3 of No Judge's 6 failures.
5. **Quoting improved:** rejected evidence fell from 11% to 4%.

## Interview questions

1. **Did the multi-agent design work better than a single agent?**
   Not on this test system. On held-out scenarios, one Sonnet agent with the same tools scored 18/20 against 16/20 for the full pipeline: no real difference at this sample size, and it was about 4× faster. My reading: with 3 services the evidence is usually a couple of queries away, so parallel specialists don't add accuracy. I'd only claim the multi-agent design helps after showing it on a bigger, noisier system.

2. **Then why keep the multi-agent design?**
   The study doesn't say it's worse, only that this sandbox can't tell them apart. The Judge did help in the misleading cases: Postgres being down, and leftover signals. In production I'd test both on real past incidents before choosing. If they still tie, the single agent wins on latency.

3. **How did you make the comparison fair?**
   Same incident: one injection, all setups at once, same alert time. Same Reporter. Same tools, and the single agent got the workers' combined budget. The single agent used the strong model, so it wasn't a strawman. The same evidence check ran for every setup, as a measurement only. Held-out scenarios were written and checked before any agent ran, and the prompts were frozen with a git tag.

4. **What's a held-out set, and what did yours show?**
   Test cases kept out of tuning. The full pipeline scored 20/20 on the 10 scenarios its prompts were tuned on and 16/20 on new ones. The difference is how much of the first score was fitting.

5. **What went wrong in your evaluation?**
   Signals leaked between incidents. Scenarios ran in a fixed order with a 90-second cooldown, but the agents look back further than that. Twice, No Judge blamed the previous incident. It was fair across setups, since they all saw the same leftover signals, but it was noise I didn't design. The fix is query windows that start at the injection, or longer gaps.

6. **What did no setup get right, and why?**
   A table lock held by another Postgres session. Every agent found the saturated connection pool, then guessed a leak in orders. The answer was in Postgres's own logs ("waiting for RowExclusiveLock"), and none of them looked there. The prompts frame the database as something orders uses, not as a service with its own logs. I didn't fix it, because changing prompts after seeing held-out results would turn that score into a training score.

7. **What does the Judge actually buy you?**
   Two things. First, evidence that can't be faked: every cited query is re-run. Second, a second look when the first story is convincing but wrong. It doesn't raise average accuracy on easy incidents, and it costs about 50% more money and time than no Judge.

8. **How much did this cost, and how did you budget it?**
   About $8.65 of $10: a $0.35 pilot on 2 scenarios to check the setup and estimate cost, then 120 runs for $8.29. The pilot is what showed that one scenario across 3 setups costs about $0.17, which set 2 repeats as the plan.

## Limitations
- 20 runs per setup per split: differences of 2–3 runs are noise.
- One test system with 3 services and one clean cause per incident.
- Leftover signals between incidents (90-second cooldown).
- The held-out scenarios were written by the same author as the prompts, though before any agent ran on them.
- One single-agent design was tested. A better prompt or tool layout might change the result, in either direction.
