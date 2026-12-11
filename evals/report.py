"""An eval run's results, and its markdown summary (one row per run, then the headline)."""

from datetime import datetime
from statistics import mean

from pydantic import BaseModel

from evals.scenario import Split
from evals.scoring import Score
from investigator.config import Pipeline
from investigator.events import InvestigationEvent
from investigator.graph.state import EvidenceCheck
from investigator.run import InvestigationResult


class RecordedEvent(BaseModel):
    # Seconds since the investigation started, so a replay can keep the original pacing.
    at_s: float
    event: InvestigationEvent


class EvalRun(BaseModel):
    scenario: str
    attempt: int
    # Which design ran (D44). Results saved before the comparison study were all "full".
    setup: Pipeline = "full"
    split: Split = "tuned"
    result: InvestigationResult | None = None
    # Evidence checks the score uses: the Judge's, or the same check run afterwards.
    checks: list[EvidenceCheck] = []
    # The run's timeline as the UI would have streamed it, kept for replays (Phase 8).
    events: list[RecordedEvent] = []
    score: Score | None = None
    grading_cost_usd: float | None = None
    error: str | None = None


class EvalReport(BaseModel):
    label: str
    # The code that was measured: a short commit hash, with "-dirty" for uncommitted changes.
    commit: str
    started_at: datetime
    cooldown_s: int
    settings: dict[str, str | int]
    runs: list[EvalRun]


def to_markdown(report: EvalReport) -> str:
    groups = list(dict.fromkeys((run.setup, run.split) for run in report.runs))
    # Tuned and held-out scores are never pooled: only the held-out one is a fair test (D46).
    both_splits = len({split for _, split in groups}) > 1
    lines = [
        f"# Eval: {report.label} ({report.started_at:%Y-%m-%d %H:%M} UTC, commit {report.commit})",
        "",
        "| Scenario | Setup | Answer | Service | Category | Explanation | Rejected evidence "
        "| Unsupported in report | Judge rounds | Cost | Time |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
        *[_row(run) for run in report.runs],
    ]
    for setup, split in groups:
        runs = [run for run in report.runs if (run.setup, run.split) == (setup, split)]
        scored = [run for run in runs if run.score is not None and run.result is not None]
        title = f"{setup}, {split}" if both_splits else setup
        lines += ["", f"## {title}", "", *_summary(scored, len(runs))]
    lines += [
        "",
        "Settings: " + ", ".join(f"{k}={v}" for k, v in sorted(report.settings.items())),
    ]
    return "\n".join(lines) + "\n"


def _row(run: EvalRun) -> str:
    if run.score is None or run.result is None:
        return f"| {run.scenario} | {run.setup} | ERROR: {run.error} | | | | | | | | |"
    s, report = run.score, run.result.report
    cost = f"${s.cost_usd:.3f}" if s.cost_usd is not None else "?"
    return (
        f"| {run.scenario} | {run.setup} | {report.root_cause_service} ({report.category}) "
        f"| {_mark(s.service_correct)} | {_mark(s.category_correct)} "
        f"| {_mark(s.explanation_correct)} | {s.evidence_rejected}/{s.evidence_total} "
        f"| {s.report_evidence_unsupported}/{s.report_evidence_total} "
        f"| {s.judge_rounds} | {cost} | {s.duration_s:.0f}s |"
    )


def _summary(scored: list[EvalRun], total: int) -> list[str]:
    if not scored:
        return [f"No run completed ({total} errors)."]
    scores = [run.score for run in scored if run.score is not None]
    graded = [s for s in scores if s.explanation_correct is not None]
    costs = [s.cost_usd for s in scores if s.cost_usd is not None]
    correct = _rate(sum(s.correct for s in scores), total)
    return [
        f"- **Root cause correct (service and category): {correct}**",
        f"- Service correct: {_rate(sum(s.service_correct for s in scores), total)}",
        f"- Category correct: {_rate(sum(s.category_correct for s in scores), total)}",
        f"- Explanation correct (LLM-graded): "
        f"{_rate(sum(bool(s.explanation_correct) for s in graded), len(graded))}",
        f"- Cited evidence rejected on re-run: {sum(s.evidence_rejected for s in scores)}"
        f"/{sum(s.evidence_total for s in scores)}",
        f"- Report evidence not backed by a verified check: "
        f"{sum(s.report_evidence_unsupported for s in scores)}"
        f"/{sum(s.report_evidence_total for s in scores)}",
        f"- Errors: {total - len(scored)}",
        f"- Mean cost ${mean(costs):.3f}, total ${sum(costs):.2f}" if costs else "- Cost unknown",
        f"- Mean time {mean(s.duration_s for s in scores):.0f}s",
    ]


def _rate(hits: int, total: int) -> str:
    return f"{hits}/{total} ({hits / total:.0%})" if total else "n/a"


def _mark(value: bool | None) -> str:
    if value is None:
        return "-"
    return "yes" if value else "no"
