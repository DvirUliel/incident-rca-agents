"""The demo export: what gets published, and that credentials never do."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from evals.demo import CredentialFoundError, DemoIndex, DemoRun, Study, export
from evals.report import EvalReport, EvalRun, RecordedEvent
from evals.scenario import EvalScenario, GroundTruth
from evals.scoring import Score
from investigator.events import ReportWritten, StatusChanged, WorkerFinding
from investigator.graph.state import Finding
from tests.evals.test_scoring import result

SCENARIO = EvalScenario(
    name="slow-provider",
    fault="slow-payment-provider",
    alert="5xx on checkout",
    warmup_seconds=1,
    ground_truth=GroundTruth(
        services=["payments"], categories=["dependency_latency"], mechanism="slow provider"
    ),
)
UNUSED = SCENARIO.model_copy(update={"name": "never-run"})


def run(setup: str, *, correct: bool = True, timeline: bool = True) -> EvalRun:
    done = result("payments" if correct else "orders")
    score = Score(
        service_correct=correct,
        category_correct=True,
        explanation_correct=correct,
        explanation_reason="",
        evidence_total=3,
        evidence_rejected=0,
        judge_rounds=1,
        cost_usd=0.05,
        duration_s=40.0,
    )
    events = [RecordedEvent(at_s=12.5, event=ReportWritten(report=done.report))]
    return EvalRun.model_validate(
        {
            "scenario": SCENARIO.name,
            "attempt": 1,
            "setup": setup,
            "split": "hard",
            "result": done,
            "score": score,
            "events": events if timeline else [],
        }
    )


def write_study(tmp_path: Path, name: str, runs: list[EvalRun]) -> Study:
    report = EvalReport(
        label=name,
        commit="abc1234",
        started_at=datetime(2026, 12, 11, tzinfo=UTC),
        cooldown_s=300,
        settings={},
        runs=runs,
    )
    (tmp_path / f"{name}.json").write_text(report.model_dump_json())
    return Study(id=name, title=name, question="?", results_file=f"{name}.json")


def test_exports_replayable_runs_and_scores_every_study(tmp_path: Path) -> None:
    old = write_study(tmp_path, "old", [run("full", timeline=False)])
    new = write_study(tmp_path, "new", [run("full"), run("single_agent", correct=False)])
    out = tmp_path / "demo"

    export([old, new], tmp_path, out, [SCENARIO, UNUSED], secrets=[])

    index = DemoIndex.model_validate_json((out / "index.json").read_text())
    assert [(s.study, s.setup, s.correct, s.runs) for s in index.scores] == [
        ("old", "full", 1, 1),
        ("new", "full", 1, 1),
        ("new", "single_agent", 0, 1),
    ]
    # Runs without a timeline are scored but can't be replayed.
    assert [r.id for r in index.runs] == [
        "new-slow-provider-full-1",
        "new-slow-provider-single_agent-1",
    ]
    assert [s.name for s in index.scenarios] == ["slow-provider"]

    replay = DemoRun.model_validate_json((out / "runs/new-slow-provider-full-1.json").read_text())
    kinds = [type(e.event) for e in replay.events]
    assert kinds == [StatusChanged, ReportWritten, StatusChanged]
    assert replay.events[0].at_s == 0
    assert replay.events[-1].at_s == 40.0  # the run's full duration, after the last event


def test_adds_the_single_agents_finding_that_old_recordings_lack(tmp_path: Path) -> None:
    single = run("single_agent")
    assert single.result is not None
    single.result.findings = [Finding(worker="generalist", status="ok", claim="payments is slow")]
    study = write_study(tmp_path, "s", [single])
    out = tmp_path / "demo"

    export([study], tmp_path, out, [SCENARIO], secrets=[])

    replay = DemoRun.model_validate_json(
        (out / "runs/s-slow-provider-single_agent-1.json").read_text()
    )
    kinds = [type(e.event) for e in replay.events]
    assert kinds == [StatusChanged, WorkerFinding, ReportWritten, StatusChanged]
    assert replay.events[1].at_s == replay.events[2].at_s == 12.5


@pytest.mark.parametrize(
    "secret", ["sk-ant-api03-abc", "ANTHROPIC_API_KEY=abc", "my-own-key-value"]
)
def test_refuses_to_write_anything_that_looks_like_a_credential(
    tmp_path: Path, secret: str
) -> None:
    leaky = run("full")
    assert leaky.result is not None
    leaky.result.report.summary = f"found {secret} in the logs"
    study = write_study(tmp_path, "leaky", [leaky])
    out = tmp_path / "demo"

    with pytest.raises(CredentialFoundError):
        export([study], tmp_path, out, [SCENARIO], secrets=["my-own-key-value"])

    assert not out.exists()
