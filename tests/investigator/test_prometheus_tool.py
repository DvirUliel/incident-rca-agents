"""Prometheus tools against responses recorded from the live sandbox during bad-deploy-payments."""

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from investigator.tools.errors import ToolError
from investigator.tools.prometheus import list_metrics, prom_query_range

FIXTURES = Path(__file__).parent / "fixtures"
PROM = "http://prometheus"
# The recorded range query ended at this instant and covered 5 minutes.
RECORDED_END = datetime.fromtimestamp(1796551650, UTC)


def client_for(routes: dict[str, httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: routes[request.url.path])
    )


def fixture(name: str, status: int = 200) -> httpx.Response:
    return httpx.Response(status, content=(FIXTURES / name).read_bytes())


async def test_parses_recorded_range_query() -> None:
    client = client_for({"/api/v1/query_range": fixture("prom_5xx_by_service.json")})

    result = await prom_query_range(
        client, PROM, "sum by (service, status)(...)", minutes=5, now=RECORDED_END
    )

    top = result.series[0]
    assert set(top.labels) == {"service", "status"}  # instance/job dropped
    assert top.labels["status"] == "502"
    assert top.max is not None and top.max > 0
    assert top.last == top.max  # errors started in the last step
    assert result.total_series == len(result.series)


async def test_series_sorted_by_peak_value() -> None:
    client = client_for({"/api/v1/query_range": fixture("prom_5xx_by_service.json")})

    result = await prom_query_range(client, PROM, "q", minutes=5, now=RECORDED_END)

    peaks = [s.max if s.max is not None else -1 for s in result.series]
    assert peaks == sorted(peaks, reverse=True)


async def test_values_are_aligned_to_steps_and_nan_becomes_none() -> None:
    now = datetime.fromtimestamp(1_000_900, UTC)  # 15-minute window -> 45s steps
    start = 1_000_000
    body = {
        "status": "success",
        "data": {
            "resultType": "matrix",
            "result": [
                {
                    "metric": {"service": "orders", "instance": "orders:8000"},
                    "values": [[start, "1.23456"], [start + 90, "NaN"], [start + 135, "2"]],
                }
            ],
        },
    }
    client = client_for({"/api/v1/query_range": httpx.Response(200, json=body)})

    result = await prom_query_range(client, PROM, "q", now=now)

    assert result.step_seconds == 45
    assert result.series[0].values == [1.235, None, None, 2.0]
    assert result.series[0].labels == {"service": "orders"}


async def test_bad_promql_becomes_tool_error() -> None:
    client = client_for({"/api/v1/query_range": fixture("prom_bad_query.json", status=400)})

    with pytest.raises(ToolError, match="unclosed left parenthesis"):
        await prom_query_range(client, PROM, "sum(rate(x[1m])", now=RECORDED_END)


async def test_catalog_hides_internals_and_collapses_histograms() -> None:
    client = client_for(
        {
            "/api/v1/label/__name__/values": fixture("prom_payments_names.json"),
            "/api/v1/metadata": fixture("prom_metadata.json"),
        }
    )

    catalog = await list_metrics(client, PROM, "payments")

    by_name = {m.name: m for m in catalog.metrics}
    assert by_name["http_request_duration_seconds"].type == "histogram"
    assert by_name["http_requests_total"].type == "counter"
    assert by_name["build_info"].help.startswith("Currently running version")
    assert not [n for n in by_name if n.endswith(("_bucket", "_created"))]
    assert not [n for n in by_name if n.startswith(("python_", "scrape_"))]


async def test_catalog_for_all_services_lists_who_exposes_each_metric() -> None:
    def route(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/label/service/values":
            return fixture("prom_services.json")
        if request.url.path == "/api/v1/metadata":
            return fixture("prom_metadata.json")
        # Every service gets payments' names, plus one metric of its own.
        service = request.url.params["match[]"].split('"')[1]
        names = httpx.Response(200, content=(FIXTURES / "prom_payments_names.json").read_bytes())
        data = names.json()["data"] + [f"{service}_only_total"]
        return httpx.Response(200, json={"status": "success", "data": data})

    client = httpx.AsyncClient(transport=httpx.MockTransport(route))
    catalog = await list_metrics(client, PROM)

    by_name = {m.name: m for m in catalog.metrics}
    assert by_name["http_requests_total"].services == ["gateway", "orders", "payments"]
    assert by_name["orders_only_total"].services == ["orders"]


async def test_unknown_service_becomes_tool_error() -> None:
    empty = httpx.Response(200, json={"status": "success", "data": []})
    client = client_for({"/api/v1/label/__name__/values": empty})

    with pytest.raises(ToolError, match="no metrics found"):
        await list_metrics(client, PROM, "billing")
