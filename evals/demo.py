"""Exports recorded eval runs as static files for the public replay demo (D50).

The demo has no backend and no API key: the UI loads these files and replays the runs. Only
the studies listed below are exported, and nothing is written if any output looks like a
credential.

    uv run python -m evals.demo
"""

import argparse
import logging
import re
import shutil
from collections.abc import Iterable
from pathlib import Path
from statistics import mean

from pydantic import BaseModel

from evals.report import EvalReport, EvalRun, RecordedEvent
from evals.scenario import EvalScenario, GroundTruth, Split, load_scenarios
from investigator.config import Pipeline, Settings
from investigator.events import ReportWritten, StatusChanged, WorkerFinding
from investigator.graph.state import RootCauseCategory
from investigator.run import InvestigationResult

log = logging.getLogger(__name__)

RESULTS_DIR = Path(__file__).parent / "results"
DEMO_DIR = Path(__file__).parents[1] / "ui" / "public" / "demo"

# Key formats of Anthropic and Langfuse, and the env var names next to a value. The export
# also refuses the actual key values from the local settings, whatever their format.
CREDENTIAL = re.compile(r"sk-ant-|sk-lf-|pk-lf-|(ANTHROPIC_API_KEY|LANGFUSE_\w+_KEY)\s*[=:]")


class Study(BaseModel):
    id: str
    title: str
    question: str
    results_file: str


STUDIES = [
    Study(
        id="study1",
        title="Study 1: tuned and held-out scenarios",
        question="Does each part of the design earn its cost?",
        results_file="20261210-152543-study.json",
    ),
    Study(
        id="study2",
        title="Study 2: hard scenarios with decoys",
        question="Can decoys lead one agent to a wrong answer?",
        results_file="20261211-102351-study2.json",
    ),
    Study(
        id="study3",
        title="Study 3: Postgres down, re-tested",
        question="Is the one gap Study 1 showed real?",
        results_file="20261211-145600-study3-postgres.json",
    ),
]


class SetupScore(BaseModel):
    study: str
    setup: Pipeline
    split: Split
    runs: int
    correct: int
    mean_cost_usd: float | None
    mean_duration_s: float | None


class DemoScenario(BaseModel):
    name: str
    split: Split
    alert: str
    ground_truth: GroundTruth


class DemoRunSummary(BaseModel):
    id: str
    study: str
    scenario: str
    # Runs of one study with the same scenario and attempt investigated the same incident.
    attempt: int
    setup: Pipeline
    correct: bool
    root_cause_service: str
    category: RootCauseCategory
    cost_usd: float | None
    duration_s: float
    judge_rounds: int


class DemoRun(DemoRunSummary):
    result: InvestigationResult
    events: list[RecordedEvent]


class DemoIndex(BaseModel):
    studies: list[Study]
    scores: list[SetupScore]
    scenarios: list[DemoScenario]
    # Only runs with a recorded timeline (Studies 2 and 3); Study 1 is in the scores only.
    runs: list[DemoRunSummary]


class CredentialFoundError(RuntimeError):
    pass


def setup_scores(study: Study, report: EvalReport) -> list[SetupScore]:
    groups = dict.fromkeys((run.setup, run.split) for run in report.runs)
    scores = []
    for setup, split in groups:
        runs = [run for run in report.runs if (run.setup, run.split) == (setup, split)]
        done = [run.score for run in runs if run.score is not None]
        costs = [s.cost_usd for s in done if s.cost_usd is not None]
        scores.append(
            SetupScore(
                study=study.id,
                setup=setup,
                split=split,
                runs=len(runs),
                # A run that crashed counts as wrong, as in the markdown results.
                correct=sum(s.correct for s in done),
                mean_cost_usd=mean(costs) if costs else None,
                mean_duration_s=mean(s.duration_s for s in done) if done else None,
            )
        )
    return scores


def demo_run(study: Study, run: EvalRun) -> DemoRun | None:
    if run.result is None or run.score is None or not run.events:
        return None
    report = run.result.report
    # The runner records the agents' events only; the API would also have streamed these two.
    end = max(run.events[-1].at_s, run.result.duration_s)
    events = [
        RecordedEvent(at_s=0, event=StatusChanged(status="running")),
        *with_single_agent_finding(run.events, run.result),
        RecordedEvent(at_s=end, event=StatusChanged(status="succeeded")),
    ]
    return DemoRun(
        id=f"{study.id}-{run.scenario}-{run.setup}-{run.attempt}",
        study=study.id,
        scenario=run.scenario,
        attempt=run.attempt,
        setup=run.setup,
        correct=run.score.correct,
        root_cause_service=report.root_cause_service,
        category=report.category,
        cost_usd=run.score.cost_usd,
        duration_s=run.score.duration_s,
        judge_rounds=run.score.judge_rounds,
        result=run.result,
        events=events,
    )


def with_single_agent_finding(
    events: list[RecordedEvent], result: InvestigationResult
) -> list[RecordedEvent]:
    """Adds the single agent's finding, which runs recorded before the fix in `from_stream` lack.

    Its exact time wasn't recorded. It existed by the time the report was written, so it's
    placed just before the report, at the report's time.
    """
    if any(isinstance(e.event, WorkerFinding) for e in events):
        return events
    findings = [f for f in result.findings if f.worker == "generalist"]
    at = next((i for i, e in enumerate(events) if isinstance(e.event, ReportWritten)), None)
    if not findings or at is None:
        return events
    added = [RecordedEvent(at_s=events[at].at_s, event=WorkerFinding(finding=f)) for f in findings]
    return [*events[:at], *added, *events[at:]]


def build(
    studies: list[Study], results_dir: Path, scenarios: list[EvalScenario]
) -> tuple[DemoIndex, list[DemoRun]]:
    scores: list[SetupScore] = []
    runs: list[DemoRun] = []
    used: set[str] = set()
    for study in studies:
        report = EvalReport.model_validate_json((results_dir / study.results_file).read_text())
        scores += setup_scores(study, report)
        runs += [r for run in report.runs if (r := demo_run(study, run)) is not None]
        used |= {run.scenario for run in report.runs}
    summary_fields = set(DemoRunSummary.model_fields)
    index = DemoIndex(
        studies=studies,
        scores=scores,
        scenarios=[
            DemoScenario(name=s.name, split=s.split, alert=s.alert, ground_truth=s.ground_truth)
            for s in scenarios
            if s.name in used
        ],
        runs=[
            DemoRunSummary.model_validate(run.model_dump(include=summary_fields)) for run in runs
        ],
    )
    return index, runs


def check_no_credentials(files: dict[str, str], secrets: Iterable[str]) -> None:
    known = [s for s in secrets if s]
    for name, text in files.items():
        if CREDENTIAL.search(text) or any(secret in text for secret in known):
            # The match itself is never logged: it may be a real key.
            raise CredentialFoundError(f"{name} looks like it contains a credential")


def export(
    studies: list[Study],
    results_dir: Path,
    out_dir: Path,
    scenarios: list[EvalScenario],
    secrets: Iterable[str],
) -> DemoIndex:
    index, runs = build(studies, results_dir, scenarios)
    files = {"index.json": index.model_dump_json()}
    files |= {f"runs/{run.id}.json": run.model_dump_json() for run in runs}
    # Everything is checked before anything is written, so a failed export leaves no files.
    check_no_credentials(files, secrets)
    shutil.rmtree(out_dir, ignore_errors=True)
    for name, text in files.items():
        path = out_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return index


def local_secrets(settings: Settings) -> list[str]:
    keys = [settings.anthropic_api_key, settings.langfuse_secret_key]
    values = [key.get_secret_value() for key in keys if key is not None]
    return [*values, settings.langfuse_public_key or ""]


def main() -> None:
    parser = argparse.ArgumentParser(description="Export recorded runs for the replay demo.")
    parser.add_argument("--out", type=Path, default=DEMO_DIR, help="output directory")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    index = export(STUDIES, RESULTS_DIR, args.out, load_scenarios(), local_secrets(Settings()))
    log.info(
        "Exported %d replayable runs and %d scores to %s",
        len(index.runs),
        len(index.scores),
        args.out,
    )


if __name__ == "__main__":
    main()
