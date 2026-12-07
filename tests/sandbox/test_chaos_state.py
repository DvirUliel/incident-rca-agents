from sandbox_common.chaos import Chaos, ChaosUpdate


def test_update_changes_only_the_given_flags() -> None:
    chaos = Chaos()
    chaos.update(ChaosUpdate(provider_latency_ms=500))
    state = chaos.update(ChaosUpdate(provider_error_rate=0.4))

    assert state.provider_latency_ms == 500
    assert state.provider_error_rate == 0.4


def test_reset_clears_flags_and_runs_cleanup_hooks() -> None:
    chaos = Chaos()
    cleaned: list[str] = []
    chaos.on_reset(lambda: cleaned.append("cache"))
    chaos.update(ChaosUpdate(leak_kb_per_order=256))

    chaos.reset()

    assert chaos.state.leak_kb_per_order == 0
    assert cleaned == ["cache"]
