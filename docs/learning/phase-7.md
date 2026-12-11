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
- **Study 2, 5 hard scenarios** (D48): decoys such as release trains, error noise and a healthy-looking provider metric. They needed 4 new chaos flags, a provider rate limit and charge limit, and several deploys per scenario. Also: a 300s cooldown, and every run's timeline is saved for replays. Frozen at `study2-freeze`.
- **Study 3** (D49): `postgres-down` re-run 4 times to test the one gap Study 1 found. No system change.

## How to run
```bash
uv run python -m evals.runner --setups full no_judge single_agent --repeat 2 --label study
uv run python -m evals.runner --split held_out --only orders-table-lock   # one held-out scenario
uv run python -m evals.runner --split hard --setups full no_judge single_agent --repeat 3 --label study2
uv run python -m evals.runner --only postgres-down --setups full single_agent --repeat 4 --label study3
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
9. `evals/results/`: `20261210-152543-study.md`, `20261211-102351-study2.md`, `20261211-145600-study3-postgres.md`
10. `evals/report.py` (`RecordedEvent`) and `_investigate` in `evals/runner.py`: how each run's timeline is saved
11. `docs/learning/decisions.md`: D44–D49

## Key concepts

**Ablation study.** Remove one part at a time and measure what changes. Taking out the Judge tests the Judge. Swapping the Planner and specialists for one agent tests the multi-agent split. Everything else stays the same: the same Reporter, the same tools, the same total tool budget, the same incident.

**Held-out set.** You can't measure a system on the data you tuned it with: the score goes up because you fitted those cases, not because the system got better. The tuned set dropped from 20/20 to 16/20 on held-out: that gap is the training-score effect, and it's exactly why the held-out set exists. Freezing the prompts with a git tag makes the rule checkable.

**Paired comparison.** All setups investigate the same injected incident at the same time. They see the same logs and metrics, so differences come from the setups and not from luck in the incident. It also cut the run time to a third.

**Measuring without changing.** For setups without a Judge, the evidence check runs after the investigation and before the reset, so the queries see the same data. It only counts; it never changes the answer. Otherwise we'd be secretly giving those setups a Judge.

**Small samples.** 20 runs per setup per split. A difference of 2 runs is 10 percentage points, but it's well within noise. The honest reading is "no measurable difference", not "the single agent is better".

**Testing a gap you've already seen.** Study 1 showed one possible gap, 2/2 against 0/2. Choosing that scenario and quoting the same runs would be cherry-picking. Re-running it on fresh incidents turns the observation into a test. Fisher's exact test asks how likely a split this lopsided is if both setups were equally good: for 6/6 against 1/6 it's under 1%.

**Screen before you scale.** Before paying for a full comparison, check the test can show a difference at all: run the strongest baseline once, cheaply. If it already solves the task, the task can't separate the designs. Study 2 skipped this step and paid about $3 to learn its tasks were too easy.

## What the studies found
| Root cause correct | Full | No Judge | Single agent |
|---|---|---|---|
| Study 1, held-out (20 runs) | 16/20 | 17/20 | 18/20 |
| Study 2, hard (15 runs) | 15/15 | 15/15 | 15/15 |
| Study 3, `postgres-down` (6 runs, with Study 1's) | 6/6 | | 1/6 |
| Mean time, Study 2 | 41s | 31s | 15s |
| Mean cost, Study 2 | $0.065 | $0.045 | $0.094 |

1. **On most incidents one agent matched the multi-agent design**, 2–4× faster. The sandbox is small, and the evidence is usually a couple of queries away, even with decoys (Study 2).
2. **Multi-agent wins when the obvious answer is wrong** (Study 3). With Postgres down, the single agent stopped after 3–4 queries and blamed orders. The specialists searched wider and found Postgres shutting down. The win comes from breadth; the Judge stepped in once in 6 runs.
3. **Cost depends on the Judge:** without it, Haiku workers plus Sonnet planning cost about half of one Sonnet agent. With it, about the same in Study 1 ($0.074–0.078 against $0.070–0.085) and 30% less in Study 2 ($0.065 against $0.094).
4. **A shared blind spot:** no setup read Postgres's own logs, so `orders-table-lock` failed in all 6 runs.
5. **A method flaw in Study 1:** the 90-second cooldown let signals leak between incidents, which caused 3 of No Judge's 6 failures. Fixed in Studies 2 and 3 with 300 seconds.
6. **Quoting improved:** rejected evidence fell from 11% to 4%.

## Interview questions

1. **Did the multi-agent design work better than a single agent?**
   Mostly no, with one clear exception. On 24 of 25 scenarios, one Sonnet agent with the same tools was as accurate and 2–4× faster. The exception is Postgres going down: the errors show up in orders, and the single agent blamed orders in 5 of 6 runs after 3–4 queries. The multi-agent setup searched logs, metrics and deploys in parallel, found "the database system is shutting down", and got 6 of 6. So multi-agent pays off when the first plausible answer is wrong and a wider search is needed to find the real one.

2. **Then why keep the multi-agent design?**
   Three reasons. It's more robust when the obvious story is wrong, which is exactly when an RCA matters most. It can be cheaper: cheap workers with a strong planner cost about half of one strong agent without the Judge, and up to 30% less with it. And it leaves a much bigger record of checked evidence. The cost is latency, 30–40s against 15s, which is fine for an incident report. If I could choose per alert, I'd start with one agent and escalate to the full pipeline when its evidence is thin.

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
   About $12.60 across three studies. Study 1 was about $8.65: a pilot, then 120 runs. Study 2 was about $3.40, and that's where I'd budget differently. I ran 45 investigations on scenarios that turned out too easy. Screening each one with the single agent first would have shown that for about $0.45. Study 3 was about $0.57, for a targeted re-test of one observation.

9. **Your hard scenarios didn't separate the designs. What went wrong?**
   They were hard for a careless reader, not a careful one. Each decoy could be ruled out by one diff or one metric, and a strong model checks those before answering. What actually separated the designs was different: a misleading first clue whose explanation needs a broad search. That's a lesson about test design. A hard task for a single agent is one where stopping early is wrong and looks right, not just one with distractions.

10. **Isn't picking `postgres-down` for Study 3 cherry-picking?**
   It would be if I'd quoted Study 1's runs alone. I picked it because Study 1 hinted at a gap, then ran it again on fresh incidents to test that, and I say so in the write-up. The fair claim is narrow: one failure pattern, confirmed. I'd want more scenarios of that type, on a bigger system, before claiming it's general.

## Limitations
- 20 runs per setup per split in Study 1, 15 in Study 2: differences of 2–3 runs are noise.
- One test system with 3 services and one clean cause per incident.
- The multi-agent win rests on one scenario, chosen after seeing results (though re-tested on fresh runs).
- Leftover signals between incidents in Study 1 (90-second cooldown); fixed for Studies 2 and 3.
- The held-out scenarios were written by the same author as the prompts, though before any agent ran on them.
- One single-agent design was tested. A better prompt or tool layout might change the result, in either direction.
