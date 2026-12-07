import math
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from pydantic import BaseModel

from investigator.tools.errors import ToolError

MAX_SERIES = 10
MAX_POINTS = 20
# Added by the scrape config to every series; they never help explain an incident.
DROPPED_LABELS = {"instance", "job"}
# Runtime internals that only add noise to the catalog.
HIDDEN_METRIC_PREFIXES = ("python_", "scrape_")
HISTOGRAM_SUFFIXES = ("_bucket", "_count", "_sum")


class Series(BaseModel):
    labels: dict[str, str]
    values: list[float | None]  # one per step from `start`; None means no sample
    min: float | None
    max: float | None
    last: float | None


class MetricResult(BaseModel):
    query: str
    start: datetime
    step_seconds: int
    series: list[Series]
    total_series: int  # before truncation to MAX_SERIES


class MetricInfo(BaseModel):
    name: str
    type: str
    help: str
    services: list[str]


class MetricCatalog(BaseModel):
    metrics: list[MetricInfo]


class _Matrix(BaseModel):
    metric: dict[str, str]
    values: list[tuple[float, str]]


class _Metadata(BaseModel):
    type: str
    help: str


async def prom_query_range(
    client: httpx.AsyncClient,
    base_url: str,
    promql: str,
    minutes: int = 15,
    now: datetime | None = None,
) -> MetricResult:
    end = now or datetime.now(UTC)
    start = end - timedelta(minutes=minutes)
    # Fixed point budget instead of a fixed step keeps the token cost flat for any window.
    step = max(15, minutes * 60 // MAX_POINTS)
    response = await client.get(
        f"{base_url}/api/v1/query_range",
        params={"query": promql, "start": start.timestamp(), "end": end.timestamp(), "step": step},
    )
    data = _check(response)
    if data["resultType"] != "matrix":
        raise ToolError(f"expected a range vector result, got {data['resultType']}")

    raw = [_Matrix.model_validate(item) for item in data["result"]]
    series = [_to_series(item, start, step) for item in raw]
    # Most active series first, so truncation drops the quiet ones.
    series.sort(key=lambda s: s.max if s.max is not None else -math.inf, reverse=True)
    return MetricResult(
        query=promql,
        start=start,
        step_seconds=step,
        series=series[:MAX_SERIES],
        total_series=len(series),
    )


async def list_metrics(
    client: httpx.AsyncClient, base_url: str, service: str | None = None
) -> MetricCatalog:
    """The metrics one service exposes, or every service's (most are shared) in one call."""
    services: list[str] = (
        [service]
        if service
        else _check(await client.get(f"{base_url}/api/v1/label/service/values"))
    )
    names = {s: await _metric_names(client, base_url, s) for s in services}
    if not any(names.values()):
        raise ToolError(f"no metrics found for service {service!r}")

    metadata = {
        name: _Metadata.model_validate(entries[0])
        for name, entries in _check(await client.get(f"{base_url}/api/v1/metadata")).items()
    }
    return MetricCatalog(metrics=_catalog(names, metadata))


async def _metric_names(client: httpx.AsyncClient, base_url: str, service: str) -> list[str]:
    response = await client.get(
        f"{base_url}/api/v1/label/__name__/values",
        params={"match[]": f'{{service="{service}"}}'},
    )
    names: list[str] = _check(response)
    return names


def _check(response: httpx.Response) -> Any:
    """Returns the raw `data` field (the caller validates it). Query errors become ToolError."""
    if response.status_code in (400, 422):
        raise ToolError(f"invalid PromQL: {response.json()['error']}")
    response.raise_for_status()
    return response.json()["data"]


def _to_series(item: _Matrix, start: datetime, step: int) -> Series:
    by_index: dict[int, float | None] = {}
    for ts, value in item.values:
        number = float(value)
        by_index[round((ts - start.timestamp()) / step)] = (
            None if math.isnan(number) else float(f"{number:.4g}")
        )
    values = [by_index.get(i) for i in range(max(by_index, default=-1) + 1)]
    present = [v for v in values if v is not None]
    return Series(
        labels={k: v for k, v in item.metric.items() if k not in DROPPED_LABELS},
        values=values,
        min=min(present, default=None),
        max=max(present, default=None),
        last=present[-1] if present else None,
    )


def _catalog(
    names_by_service: dict[str, list[str]], metadata: dict[str, _Metadata]
) -> list[MetricInfo]:
    """Hides internals, collapses a histogram's _bucket/_count/_sum into one entry, and lists
    which services expose each metric."""
    services_by_name: dict[str, set[str]] = {}
    for service, names in names_by_service.items():
        for name in names:
            if name.endswith("_created") or name.startswith(HIDDEN_METRIC_PREFIXES):
                continue
            base = next(
                (name.removesuffix(s) for s in HISTOGRAM_SUFFIXES if name.endswith(s)),
                name,
            )
            if base in metadata and metadata[base].type == "histogram":
                name = base
            services_by_name.setdefault(name, set()).add(service)
    return [
        MetricInfo(
            name=name,
            type=metadata[name].type if name in metadata else "unknown",
            help=metadata[name].help if name in metadata else "",
            services=sorted(services),
        )
        for name, services in sorted(services_by_name.items())
    ]
