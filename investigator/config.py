from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: SecretStr | None = None

    # Strong model where reasoning matters, cheap one for tool-heavy workers (see D3).
    planner_model: str = "claude-sonnet-5-5"
    judge_model: str = "claude-sonnet-5-5"
    reporter_model: str = "claude-sonnet-5-5"
    worker_model: str = "claude-haiku-5-5"

    database_url: str = "postgresql://rca:rca@localhost:55432/rca"
    prometheus_url: str = "http://localhost:9090"
    loki_url: str = "http://localhost:3100"

    judge_max_iterations: int = Field(default=2, ge=0, le=5)
    worker_max_tool_calls: int = Field(default=6, ge=1)
    worker_timeout_seconds: float = Field(default=60.0, gt=0)

    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
