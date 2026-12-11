"""Runs the investigator against every scenario and scores it.

uv run python -m evals.runner                       # all scenarios once
uv run python -m evals.runner --only postgres-down  # a subset
uv run python -m evals.runner --split held_out      # only the held-out test set
uv run python -m evals.runner --split hard          # the hard set (D48)
uv run python -m evals.runner --repeat 3 --label baseline
uv run python -m evals.runner --setups full no_judge single_agent --label compare

Each scenario: reset -> cooldown -> inject -> warmup -> investigate (every setup at once,
same alert time) -> check evidence -> reset -> score.
Calls the real Claude API (about $0.06 per scenario). Results go to evals/results/.
"""

import argparse
import asyncio
import logging
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic
from typing import Any, get_args

from langchain_core.language_models import BaseChatModel
from sandbox_chaos import control

from evals.audit import audit_evidence
from evals.report import EvalReport, EvalRun, RecordedEvent, to_markdown
from evals.scenario import EvalScenario, Split, load_scenarios
from evals.scoring import grade_explanation, score
from investigator.config import Pipeline, Settings, get_settings
from investigator.events import from_stream
from investigator.graph.llm import MissingApiKeyError, chat_model
from investigator.pricing import cost_usd
from investigator.run import investigate

logger = logging.getLogger("evals")
RESULTS_DIR = Path(__file__).parent / "results"
ALERT_DELAY_S = 30
# Settings that change behaviour, recorded with every result so runs can be compared.
RECORDED_SETTINGS = {
    "planner_model",
    "worker_model",
    "judge_model",
    "reporter_model",
    "planner_effort",
    "worker_effort",
    "judge_effort",
    "reporter_effort",
    "judge_max_iterations",
    "worker_max_tool_calls",
}


async def run_scenario(
    scenario: EvalScenario,
    attempt: int,
    setups: list[Pipeline],
    settings: Settings,
    grader: BaseChatModel | None,
    cooldown_s: int,
) -> list[EvalRun]:
    """One injected incident, investigated by every setup at once.

    Running the setups side by side on the same fault and alert time means they see the same
    evidence, so differences come from the design, not from a different incident.
    """
    runs = [
        EvalRun(scenario=scenario.name, attempt=attempt, setup=setup, split=scenario.split)
        for setup in setups
    ]
    # Reset before as well as after: a crashed earlier run may have left a fault behind.
    await asyncio.to_thread(control.reset)
    # Let rates and logs from the previous incident age out of short query windows.
    await asyncio.sleep(cooldown_s)
    await asyncio.to_thread(control.inject, scenario.fault)
    # Real alerts fire once a threshold has been crossed for a while, not at the fault itself.
    fired_at = datetime.now(UTC) + timedelta(seconds=ALERT_DELAY_S)
    try:
        await asyncio.sleep(scenario.warmup_seconds)
        await asyncio.gather(*(_investigate(run, scenario, fired_at, settings) for run in runs))
    finally:
        await asyncio.to_thread(control.reset)
    for run in runs:
        await _score(run, scenario, grader)
    return runs


async def _investigate(
    run: EvalRun, scenario: EvalScenario, fired_at: datetime, settings: Settings
) -> None:
    setup_settings = settings.model_copy(update={"pipeline": run.setup})
    start = monotonic()

    async def record(mode: str, chunk: Any) -> None:
        at_s = round(monotonic() - start, 2)
        run.events += [RecordedEvent(at_s=at_s, event=e) for e in from_stream(mode, chunk)]

    try:
        run.result = await investigate(scenario.alert, fired_at, setup_settings, record)
        # Checked while the fault is still injected, like the Judge does during a run.
        run.checks = await audit_evidence(run.result, setup_settings)
    except Exception as exc:
        # One broken run is recorded as an error; the rest of the eval goes on.
        logger.exception("scenario %s (%s) failed", scenario.name, run.setup)
        run.error = f"{type(exc).__name__}: {exc}"


async def _score(run: EvalRun, scenario: EvalScenario, grader: BaseChatModel | None) -> None:
    if run.result is None:
        return
    grade = None
    if grader is not None:
        try:
            grade, call = await grade_explanation(grader, run.result.report, scenario.ground_truth)
            run.grading_cost_usd = cost_usd([call])
        except Exception:
            logger.exception("grading %s failed", scenario.name)
    run.score = score(run.result, scenario.ground_truth, grade, run.checks)


async def run_all(
    scenarios: list[EvalScenario], args: argparse.Namespace, settings: Settings
) -> EvalReport:
    grader = None if args.no_grade else chat_model(settings, settings.judge_model, "low")
    report = EvalReport(
        label=args.label,
        commit=current_commit(),
        started_at=datetime.now(UTC),
        cooldown_s=args.cooldown,
        settings=settings.model_dump(include=RECORDED_SETTINGS),
        runs=[],
    )
    total = len(scenarios) * args.repeat
    done = 0
    for attempt in range(1, args.repeat + 1):
        for scenario in scenarios:
            done += 1
            print(f"[{done}/{total}] {scenario.name} ...", flush=True)
            runs = await run_scenario(
                scenario, attempt, args.setups, settings, grader, args.cooldown
            )
            report.runs.extend(runs)
            for run in runs:
                print(f"    {run.setup}: {_one_line(run)}", flush=True)
    return report


def current_commit() -> str:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], capture_output=True, text=True).stdout.strip()

    commit = git("rev-parse", "--short", "HEAD") or "unknown"
    return f"{commit}-dirty" if git("status", "--porcelain") else commit


def _one_line(run: EvalRun) -> str:
    if run.score is None or run.result is None:
        return f"ERROR {run.error}"
    verdict = "CORRECT" if run.score.correct else "WRONG"
    report = run.result.report
    cost = f"${run.score.cost_usd:.3f}" if run.score.cost_usd is not None else "$?"
    return (
        f"{verdict}: {report.root_cause_service} ({report.category}), "
        f"{run.score.judge_rounds} judge rounds, {cost}, {run.score.duration_s:.0f}s"
    )


def save(report: EvalReport) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    stem = f"{report.started_at:%Y%m%d-%H%M%S}-{report.label}"
    (RESULTS_DIR / f"{stem}.json").write_text(report.model_dump_json(indent=2))
    markdown = RESULTS_DIR / f"{stem}.md"
    markdown.write_text(to_markdown(report))
    return markdown


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the investigator on the scenarios.")
    parser.add_argument("--only", nargs="+", metavar="SCENARIO", help="run only these")
    parser.add_argument("--split", choices=get_args(Split), help="run only this split (D46)")
    parser.add_argument("--repeat", type=int, default=1, help="runs per scenario")
    # Longer than how far back the agents look, so the previous incident has aged out (D48).
    parser.add_argument("--cooldown", type=int, default=300, help="seconds healthy before inject")
    parser.add_argument("--label", default="run", help="name for the results files")
    parser.add_argument(
        "--setups",
        nargs="+",
        choices=get_args(Pipeline),
        default=["full"],
        help="designs to compare on each injected incident (D44)",
    )
    parser.add_argument("--no-grade", action="store_true", help="skip the LLM explanation grader")
    args = parser.parse_args()

    settings = get_settings()
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    scenarios = load_scenarios()
    if args.only:
        unknown = set(args.only) - {s.name for s in scenarios}
        if unknown:
            sys.exit(f"unknown scenarios: {', '.join(sorted(unknown))}")
        scenarios = [s for s in scenarios if s.name in args.only]
    if args.split:
        scenarios = [s for s in scenarios if s.split == args.split]

    try:
        report = asyncio.run(run_all(scenarios, args, settings))
    except MissingApiKeyError as exc:
        sys.exit(f"error: {exc}")
    path = save(report)
    print(f"\n{path.read_text()}\nSaved to {path.parent}/{path.stem}.{{json,md}}")


if __name__ == "__main__":
    main()
