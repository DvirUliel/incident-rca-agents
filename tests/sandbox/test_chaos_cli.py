import json
from pathlib import Path

import pytest
from sandbox_chaos import control, deploys
from sandbox_chaos.scenarios import SCENARIOS


def test_every_deploy_scenario_has_a_diff_file() -> None:
    for scenario in SCENARIOS.values():
        if scenario.deploy:
            assert (deploys.DIFFS_DIR / scenario.deploy.diff_file).exists(), scenario.name


def test_seed_diffs_exist() -> None:
    for entry in json.loads(deploys.SEED_FILE.read_text()):
        assert (deploys.DIFFS_DIR / entry["diff_file"]).exists(), entry["id"]


def test_reset_then_record_deploy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deploys, "LOG_FILE", tmp_path / "deploys.json")

    deploys.reset_log()
    seeded = json.loads(deploys.LOG_FILE.read_text())
    deploy = SCENARIOS["bad-deploy-payments"].deploy
    assert deploy is not None
    deploys.record_deploy(deploy)
    records = json.loads(deploys.LOG_FILE.read_text())

    assert len(records) == len(seeded) + 1
    assert records[-1]["version"] == "1.4.0"
    assert all("hours_ago" not in r for r in records)
    assert [r["deployed_at"] for r in records] == sorted(r["deployed_at"] for r in records)


def test_scenarios_only_stop_containers_that_reset_restarts() -> None:
    for scenario in SCENARIOS.values():
        assert set(scenario.stop) <= set(control.STOPPABLE), scenario.name


def test_scenarios_only_call_known_services() -> None:
    for scenario in SCENARIOS.values():
        assert {c.service for c in scenario.calls} <= set(control.SERVICE_URLS), scenario.name
