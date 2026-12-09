"""The lab API with a fake sandbox: scenarios, inject, reset and the one-at-a-time rule."""

import threading
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from evals.lab import create_lab
from evals.scenario import EvalScenario, GroundTruth

SCENARIO = EvalScenario(
    name="bad-deploy-payments",
    fault="bad-deploy-payments",
    alert="High 5xx error rate on gateway POST /checkout",
    warmup_seconds=45,
    ground_truth=GroundTruth(
        services=["payments"], categories=["code_change"], mechanism="SECRET MECHANISM"
    ),
)


class FakeChaos:
    def __init__(self) -> None:
        self.injected: list[str] = []
        self.resets = 0
        self.flags: dict[str, dict[str, object]] = {"payments": {}}
        self.hold = threading.Event()
        self.hold.set()
        self.resetting = threading.Event()
        self.unreachable = False

    def inject(self, name: str) -> list[str]:
        self.injected.append(name)
        self.flags = {"payments": {"release": "1.4.0"}}
        return []

    def reset(self) -> list[str]:
        self.resetting.set()
        self.hold.wait(5)
        self.resets += 1
        self.flags = {"payments": {}}
        return []

    def status(self) -> dict[str, dict[str, object]]:
        if self.unreachable:
            raise httpx.ConnectError("refused")
        return self.flags


@pytest.fixture
def chaos() -> FakeChaos:
    return FakeChaos()


@pytest.fixture
def lab(chaos: FakeChaos) -> Iterator[TestClient]:
    with TestClient(create_lab(chaos, [SCENARIO])) as client:
        yield client


def test_scenarios_show_the_alert_but_never_the_answer(lab: TestClient) -> None:
    response = lab.get("/scenarios")

    assert response.status_code == 200
    [scenario] = response.json()
    assert scenario["alert"] == SCENARIO.alert
    assert scenario["warmup_seconds"] == 45
    assert "SECRET MECHANISM" not in response.text
    assert "ground_truth" not in response.text


def test_inject_then_reset(lab: TestClient, chaos: FakeChaos) -> None:
    injected = lab.post("/inject", json={"scenario": "bad-deploy-payments"}).json()

    assert chaos.injected == ["bad-deploy-payments"]
    assert injected["injected"] == "bad-deploy-payments"
    assert injected["injected_at"] is not None
    assert injected["services"] == [{"service": "payments", "flags": {"release": "1.4.0"}}]

    reset = lab.post("/reset").json()
    assert chaos.resets == 1
    assert (reset["injected"], reset["injected_at"]) == (None, None)


def test_a_second_inject_needs_a_reset_first(lab: TestClient, chaos: FakeChaos) -> None:
    lab.post("/inject", json={"scenario": "bad-deploy-payments"})
    again = lab.post("/inject", json={"scenario": "bad-deploy-payments"})

    assert again.status_code == 409
    assert chaos.injected == ["bad-deploy-payments"]


def test_unknown_scenario_is_404(lab: TestClient, chaos: FakeChaos) -> None:
    assert lab.post("/inject", json={"scenario": "nope"}).status_code == 404
    assert chaos.injected == []


def test_only_one_inject_or_reset_at_a_time(lab: TestClient, chaos: FakeChaos) -> None:
    chaos.hold.clear()
    slow_reset = threading.Thread(target=lambda: lab.post("/reset"))
    slow_reset.start()
    try:
        assert chaos.resetting.wait(5)
        busy = lab.post("/inject", json={"scenario": "bad-deploy-payments"})
        assert busy.status_code == 409
        assert "busy" in busy.json()["detail"]
    finally:
        chaos.hold.set()
        slow_reset.join()
    assert chaos.injected == []


def test_a_stopped_sandbox_is_503(lab: TestClient, chaos: FakeChaos) -> None:
    chaos.unreachable = True
    response = lab.get("/status")

    assert response.status_code == 503
    assert "running" in response.json()["detail"]
