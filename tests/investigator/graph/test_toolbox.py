"""Default query windows are anchored to the alert, not to an arbitrary lookback."""

from datetime import UTC, datetime, timedelta

import httpx

from investigator.graph.toolbox import LokiArgs, build_toolbox, default_minutes
from tests.investigator.graph.fakes import make_settings

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


def test_default_window_starts_five_minutes_before_the_alert() -> None:
    assert default_minutes(NOW, NOW - timedelta(seconds=20)) == 1 + 5
    assert default_minutes(NOW, NOW - timedelta(minutes=12)) == 12 + 5


def test_alert_in_the_future_still_gives_the_baseline() -> None:
    assert default_minutes(NOW, NOW + timedelta(seconds=30)) == 5


async def test_loki_uses_the_default_window_when_minutes_is_empty() -> None:
    seen: list[httpx.Request] = []

    def loki(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": {"resultType": "streams", "result": []}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(loki))
    tools = build_toolbox(make_settings(), client, NOW, NOW - timedelta(minutes=2))
    await tools["logs"][0].run(LokiArgs(logql='{service="orders"}'))

    start_ns = int(seen[0].url.params["start"])
    assert datetime.fromtimestamp(start_ns / 1e9, UTC) == NOW - timedelta(minutes=7)
