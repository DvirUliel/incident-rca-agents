"""Adapts the plain tool functions to what the LLM sees: a name, a description, an args schema.

Each tool here only fills in what the model shouldn't control (HTTP client, URLs, paths, and
`now`), then calls the function from investigator/tools.
"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from pydantic import BaseModel, Field

from investigator.config import Settings
from investigator.graph.state import WorkerKind
from investigator.tools.deploys import get_deploy_diff, list_deploys
from investigator.tools.loki import loki_query
from investigator.tools.prometheus import list_metrics, prom_query_range


@dataclass(frozen=True)
class AgentTool:
    name: str
    description: str
    args_schema: type[BaseModel]
    run: Callable[[Any], Awaitable[BaseModel]]  # receives an instance of args_schema

    def spec(self) -> dict[str, Any]:
        """The tool definition in the format the Anthropic API expects."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.args_schema.model_json_schema(),
        }


Toolbox = Mapping[WorkerKind, list[AgentTool]]
ToolboxFactory = Callable[[datetime], Toolbox]


class LokiArgs(BaseModel):
    logql: str = Field(description='LogQL log query, e.g. {service="orders", level="error"}')
    minutes: int = Field(default=15, ge=1, le=180, description="How far back to look")
    limit: int = Field(default=30, ge=1, le=100, description="Max lines to return")


class PromArgs(BaseModel):
    promql: str = Field(description="PromQL expression evaluated as a range query")
    minutes: int = Field(default=15, ge=1, le=180, description="How far back to look")


class ServiceArgs(BaseModel):
    service: str = Field(description="Service name, e.g. orders")


class ListDeploysArgs(BaseModel):
    since_hours: int = Field(default=24, ge=1, le=168)
    service: str | None = Field(default=None, description="Only this service (optional)")


class DeployIdArgs(BaseModel):
    deploy_id: str = Field(description="Deploy id from list_deploys, e.g. dep_1a2b3c4d")


def build_toolbox(settings: Settings, client: httpx.AsyncClient, now: datetime) -> Toolbox:
    async def run_loki(args: LokiArgs) -> BaseModel:
        return await loki_query(
            client, settings.loki_url, args.logql, args.minutes, args.limit, now=now
        )

    async def run_prom(args: PromArgs) -> BaseModel:
        return await prom_query_range(
            client, settings.prometheus_url, args.promql, args.minutes, now=now
        )

    async def run_list_metrics(args: ServiceArgs) -> BaseModel:
        return await list_metrics(client, settings.prometheus_url, args.service)

    # The deploy tools read small local files, so they're fine to call directly.
    async def run_list_deploys(args: ListDeploysArgs) -> BaseModel:
        return list_deploys(settings.deploys_log_path, args.since_hours, args.service, now=now)

    async def run_deploy_diff(args: DeployIdArgs) -> BaseModel:
        return get_deploy_diff(settings.deploys_log_path, settings.deploy_diffs_dir, args.deploy_id)

    return {
        "logs": [
            AgentTool(
                "loki_query",
                "Search logs in Loki with a LogQL log query. Labels: service, level. "
                "Returns the newest matching lines first.",
                LokiArgs,
                run_loki,
            ),
        ],
        "metrics": [
            AgentTool(
                "list_metrics",
                "List the metrics a service exposes, with type and description. "
                "Call this before writing PromQL.",
                ServiceArgs,
                run_list_metrics,
            ),
            AgentTool(
                "prom_query_range",
                "Run a PromQL range query. Returns up to 10 series with min/max/last values.",
                PromArgs,
                run_prom,
            ),
        ],
        "deploy": [
            AgentTool(
                "list_deploys",
                "List recent deploys, newest first.",
                ListDeploysArgs,
                run_list_deploys,
            ),
            AgentTool(
                "get_deploy_diff",
                "Show the code diff of one deploy.",
                DeployIdArgs,
                run_deploy_diff,
            ),
        ],
    }
