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


def test_held_out_set_has_ten_scenarios_with_varied_alerts() -> None:
    held_out = [s for s in load_scenarios() if s.split == "held_out"]
    assert len(held_out) == 10
    # The point of the held-out set (D46): not one alert repeated across most scenarios.
    assert len({s.alert for s in held_out}) == len(held_out)


def test_hard_set_has_five_scenarios_with_varied_alerts() -> None:
    hard = [s for s in load_scenarios() if s.split == "hard"]
    assert len(hard) == 5
    assert len({s.alert for s in hard}) == len(hard)
