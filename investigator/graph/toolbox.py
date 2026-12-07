"""Adapts the plain tool functions to what the LLM sees: a name, a description, an args schema.

Each tool here only fills in what the model shouldn't control (HTTP client, URLs, paths, and
`now`), then calls the function from investigator/tools.
"""

import math
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from investigator.config import Settings
from investigator.graph.state import WorkerKind
from investigator.tools.deploys import get_deploy_diff, list_deploys
from investigator.tools.loki import loki_query
from investigator.tools.prometheus import list_metrics, prom_query_range

# How the Judge looks for a cited snippet in a re-run result: "text" needs the words
# verbatim, "numbers" needs the quoted values (models restate metrics instead of copying JSON).
SnippetMatch = Literal["text", "numbers"]


@dataclass(frozen=True)
class AgentTool:
    name: str
    description: str
    args_schema: type[BaseModel]
    run: Callable[[Any], Awaitable[BaseModel]]  # receives an instance of args_schema
    # The argument an evidence item's `query` refers to; None if the tool has none.
    query_arg: str | None = None
    snippet_match: SnippetMatch = "text"

    def spec(self) -> dict[str, Any]:
        """The tool definition in the format the Anthropic API expects."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.args_schema.model_json_schema(),
        }


Toolbox = Mapping[WorkerKind, list[AgentTool]]
# Built per investigation from (started_at, fired_at): the times every window is anchored to.
ToolboxFactory = Callable[[datetime, datetime], Toolbox]

# Minutes before the alert fired that a default window includes, as the "before" baseline.
BASELINE_MINUTES = 5
_WINDOW = (
    "How far back from now to look. Leave empty for the default, from 5 minutes before the "
    "alert fired until now. Larger windows mix in earlier, unrelated incidents: only widen "
    "it to follow a slow trend such as memory growth"
)


class LokiArgs(BaseModel):
    logql: str = Field(description='LogQL log query, e.g. {service="orders", level="error"}')
    minutes: int | None = Field(default=None, ge=1, le=180, description=_WINDOW)
    limit: int = Field(default=30, ge=1, le=100, description="Max lines to return")


class PromArgs(BaseModel):
    promql: str = Field(description="PromQL expression evaluated as a range query")
    minutes: int | None = Field(default=None, ge=1, le=180, description=_WINDOW)


class CatalogArgs(BaseModel):
    service: str | None = Field(
        default=None, description="Only this service, e.g. orders. Leave empty for all services"
    )


class ListDeploysArgs(BaseModel):
    since_hours: int = Field(default=24, ge=1, le=168)
    service: str | None = Field(default=None, description="Only this service (optional)")


class DeployIdArgs(BaseModel):
    deploy_id: str = Field(description="Deploy id from list_deploys, e.g. dep_1a2b3c4d")


def default_minutes(now: datetime, fired_at: datetime) -> int:
    since_fired = math.ceil(max((now - fired_at).total_seconds(), 0) / 60)
    return min(since_fired + BASELINE_MINUTES, 180)


def build_toolbox(
    settings: Settings, client: httpx.AsyncClient, now: datetime, fired_at: datetime
) -> Toolbox:
    # Without a window, agents in Phase 2 looked back hours and mixed in earlier incidents.
    window = default_minutes(now, fired_at)

    async def run_loki(args: LokiArgs) -> BaseModel:
        return await loki_query(
            client, settings.loki_url, args.logql, args.minutes or window, args.limit, now=now
        )

    async def run_prom(args: PromArgs) -> BaseModel:
        return await prom_query_range(
            client, settings.prometheus_url, args.promql, args.minutes or window, now=now
        )

    async def run_list_metrics(args: CatalogArgs) -> BaseModel:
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
                query_arg="logql",
            ),
        ],
        "metrics": [
            AgentTool(
                "list_metrics",
                "List metric names with type, description and the services exposing them. "
                "Call it once, without a service, before writing PromQL.",
                CatalogArgs,
                run_list_metrics,
                query_arg="service",
            ),
            AgentTool(
                "prom_query_range",
                "Run a PromQL range query. Returns up to 10 series with min/max/last values.",
                PromArgs,
                run_prom,
                query_arg="promql",
                snippet_match="numbers",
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
                query_arg="deploy_id",
            ),
        ],
    }
