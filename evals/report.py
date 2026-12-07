"""An eval run's results, and its markdown summary (one row per run, then the headline)."""

from datetime import datetime
from statistics import mean

from pydantic import BaseModel

from evals.scoring import Score
from investigator.run import InvestigationResult


class EvalRun(BaseModel):
    scenario: str
    attempt: int
    result: InvestigationResult | None = None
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
    scored = [run for run in report.runs if run.score is not None and run.result is not None]
    lines = [
        f"# Eval: {report.label} ({report.started_at:%Y-%m-%d %H:%M} UTC, commit {report.commit})",
        "",
        "| Scenario | Answer | Service | Category | Explanation | Rejected evidence "
        "| Judge rounds | Cost | Time |",
        "|---|---|---|---|---|---|---|---|---|",
        *[_row(run) for run in report.runs],
        "",
        *_summary(scored, len(report.runs)),
        "",
        "Settings: " + ", ".join(f"{k}={v}" for k, v in sorted(report.settings.items())),
    ]
    return "\n".join(lines) + "\n"


def _row(run: EvalRun) -> str:
    if run.score is None or run.result is None:
        return f"| {run.scenario} | ERROR: {run.error} | | | | | | | |"
    s, report = run.score, run.result.report
    cost = f"${s.cost_usd:.3f}" if s.cost_usd is not None else "?"
    return (
        f"| {run.scenario} | {report.root_cause_service} ({report.category}) "
        f"| {_mark(s.service_correct)} | {_mark(s.category_correct)} "
        f"| {_mark(s.explanation_correct)} | {s.evidence_rejected}/{s.evidence_total} "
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
        f"- Evidence rejected by the Judge: {sum(s.evidence_rejected for s in scores)}"
        f"/{sum(s.evidence_total for s in scores)}",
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
