"""The runner's contract for the comparison study, with the sandbox and the agents faked."""

import asyncio
from datetime import datetime
from typing import Any

import pytest
from sandbox_chaos import control

from evals import runner
from evals.scenario import EvalScenario, GroundTruth
from investigator.config import Settings
from investigator.events import ReportWritten
from investigator.run import OnEvent
from tests.evals.test_scoring import result
from tests.investigator.graph.fakes import make_settings

SCENARIO = EvalScenario(
    name="slow-provider",
    fault="slow-payment-provider",
    alert="5xx on checkout",
    warmup_seconds=1,
    ground_truth=GroundTruth(
        services=["payments"], categories=["dependency_latency"], mechanism="slow provider"
    ),
)


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any]]:
    log: list[tuple[str, Any]] = []

    async def no_sleep(_: float) -> None:
        return None

    async def investigate(
        alert: str, fired_at: datetime, settings: Settings, on_event: OnEvent
    ) -> Any:
        log.append(("investigate", (settings.pipeline, fired_at)))
        done = result()
        await on_event("updates", {"reporter": {"report": done.report}})
        return done

    async def audit(run_result: Any, settings: Settings) -> list[Any]:
        log.append(("audit", settings.pipeline))
        return []

    monkeypatch.setattr(asyncio, "sleep", no_sleep)
    monkeypatch.setattr(control, "inject", lambda fault: log.append(("inject", fault)))
    monkeypatch.setattr(control, "reset", lambda: log.append(("reset", None)))
    monkeypatch.setattr(runner, "investigate", investigate)
    monkeypatch.setattr(runner, "audit_evidence", audit)
    return log


async def test_every_setup_investigates_the_same_incident_before_the_reset(
    calls: list[tuple[str, Any]],
) -> None:
    setups: list[Any] = ["full", "no_judge", "single_agent"]

    runs = await runner.run_scenario(SCENARIO, 1, setups, make_settings(), None, 0)

    assert [run.setup for run in runs] == setups
    assert all(run.score is not None and run.score.correct for run in runs)
    assert [name for name, _ in calls].count("inject") == 1
    investigated = [arg for name, arg in calls if name == "investigate"]
    assert sorted(pipeline for pipeline, _ in investigated) == sorted(setups)
    assert len({fired_at for _, fired_at in investigated}) == 1
    # Evidence is checked while the fault is still injected: before the final reset.
    names = [name for name, _ in calls]
    assert max(i for i, n in enumerate(names) if n == "audit") < len(names) - 1
    assert names[-1] == "reset"


async def test_each_run_keeps_its_timeline_for_replays(calls: list[tuple[str, Any]]) -> None:
    runs = await runner.run_scenario(
        SCENARIO, 1, ["full", "single_agent"], make_settings(), None, 0
    )

    for run in runs:
        assert [type(e.event) for e in run.events] == [ReportWritten]
        assert run.events[0].at_s >= 0
