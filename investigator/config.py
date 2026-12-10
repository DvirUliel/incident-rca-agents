from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

Effort = Literal["low", "medium", "high", "xhigh", "max"]
# Which investigation design runs (D44). Only "full" is the product; the other two exist so
# the comparison study can measure what the Planner, the specialists and the Judge add.
Pipeline = Literal["full", "no_judge", "single_agent"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: SecretStr | None = None

    # Strong model where reasoning matters, cheap one for tool-heavy workers (see D3).
    planner_model: str = "claude-sonnet-5-5"
    judge_model: str = "claude-sonnet-5-5"
    reporter_model: str = "claude-sonnet-5-5"
    worker_model: str = "claude-haiku-5-5"
    # How much the model thinks before answering. Workers run many short tool turns, so they
    # think less; the planner and reporter do the reasoning that matters.
    planner_effort: Effort = "medium"
    judge_effort: Effort = "medium"
    reporter_effort: Effort = "medium"
    worker_effort: Effort = "low"
    llm_max_retries: int = Field(default=3, ge=0)

    # The investigator's own database (rca-db), separate from the sandbox Postgres it may be
    # investigating: the postgres-down scenario must not take the investigator down with it.
    database_url: str = "postgresql://rca:rca@localhost:55433/rca"
    db_pool_max_size: int = Field(default=10, ge=1)
    prometheus_url: str = "http://localhost:9090"
    loki_url: str = "http://localhost:3100"
    # Stands in for a CI/CD system's release history. Relative to the repo root.
    deploys_log_path: Path = Path("sandbox/deploys/deploys.json")
    deploy_diffs_dir: Path = Path("sandbox/deploys/diffs")
    # The architecture an on-call engineer would know: who calls whom.
    topology_path: Path = Path("sandbox/topology.json")

    pipeline: Pipeline = "full"

    # Follow-up rounds the Judge may request before the report is written anyway.
    judge_max_iterations: int = Field(default=2, ge=0, le=5)
    worker_max_tool_calls: int = Field(default=6, ge=1)
    worker_timeout_seconds: float = Field(default=60.0, gt=0)
    tool_retry_attempts: int = Field(default=3, ge=1)
    tool_retry_base_delay_s: float = Field(default=0.5, ge=0)

    # Each investigation costs money and queries the backends, so only a few run at once;
    # the rest wait as "queued".
    max_concurrent_investigations: int = Field(default=2, ge=1)
    # Hard limit for one investigation, follow-up rounds included (a normal one takes ~1 min).
    investigation_timeout_seconds: float = Field(default=600.0, gt=0)

    # Tracing to Langfuse (D43). Off unless both keys are set, so tests and CI never send data.
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"

    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
