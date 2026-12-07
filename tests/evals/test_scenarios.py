from sandbox_chaos.scenarios import SCENARIOS

from evals.scenario import load_scenarios


def test_there_are_at_least_ten_scenarios() -> None:
    assert len(load_scenarios()) >= 10


def test_every_scenario_injects_a_real_fault() -> None:
    for scenario in load_scenarios():
        assert scenario.fault in SCENARIOS, scenario.name


def test_scenario_names_are_unique() -> None:
    names = [s.name for s in load_scenarios()]
    assert len(names) == len(set(names))
