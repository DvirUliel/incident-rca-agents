import pytest
from pydantic import ValidationError

from investigator.config import Settings


def test_defaults_load_without_env_file() -> None:
    settings = Settings(_env_file=None)
    assert settings.worker_model == "claude-haiku-5-5"
    assert settings.judge_max_iterations == 2


def test_env_vars_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORKER_MODEL", "claude-sonnet-5-5")
    monkeypatch.setenv("JUDGE_MAX_ITERATIONS", "1")
    settings = Settings(_env_file=None)
    assert settings.worker_model == "claude-sonnet-5-5"
    assert settings.judge_max_iterations == 1


def test_invalid_value_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JUDGE_MAX_ITERATIONS", "50")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_api_key_is_hidden_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    settings = Settings(_env_file=None)
    assert "sk-secret" not in repr(settings)
    assert settings.anthropic_api_key is not None
    assert settings.anthropic_api_key.get_secret_value() == "sk-secret"
