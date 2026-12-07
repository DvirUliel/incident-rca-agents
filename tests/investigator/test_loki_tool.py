"""loki_query against a response recorded from the live sandbox during bad-deploy-payments."""

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from investigator.tools.errors import ToolError
from investigator.tools.loki import MAX_LINE_CHARS, _compact, loki_query

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 6, 10, 8, tzinfo=UTC)
LOKI = "http://loki"


def client_returning(
    response: httpx.Response, seen: list[httpx.Request] | None = None
) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return response

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def recorded(name: str) -> httpx.Response:
    return httpx.Response(200, content=(FIXTURES / name).read_bytes())


async def test_parses_recorded_error_logs() -> None:
    client = client_returning(recorded("loki_payments_errors.json"))

    result = await loki_query(client, LOKI, '{service="payments", level="error"}', now=NOW)

    assert len(result.lines) == 3
    assert all(line.service == "payments" for line in result.lines)
    assert [line.ts for line in result.lines] == sorted(
        (line.ts for line in result.lines), reverse=True
    )


async def test_traceback_keeps_the_exception_and_stays_short() -> None:
    client = client_returning(recorded("loki_payments_errors.json"))

    result = await loki_query(client, LOKI, '{service="payments"}', now=NOW)

    traceback_line = next(line.line for line in result.lines if "exc" in line.line)
    assert "AttributeError: 'NoneType' object has no attribute 'upper'" in traceback_line
    # The frame that raised, with its code, survives the trimming.
    assert "payments_service/main.py" in traceback_line
    assert "request.currency.upper()" in traceback_line
    assert len(traceback_line) <= MAX_LINE_CHARS
    assert "ts" not in json.loads(traceback_line)


async def test_sends_window_anchored_to_now() -> None:
    seen: list[httpx.Request] = []
    client = client_returning(recorded("loki_payments_errors.json"), seen)

    await loki_query(client, LOKI, '{service="orders"}', minutes=10, limit=5, now=NOW)

    params = seen[0].url.params
    assert params["end"] == str(int(NOW.timestamp() * 1e9))
    assert int(params["end"]) - int(params["start"]) == 10 * 60 * 10**9
    assert params["limit"] == "5"
    assert params["direction"] == "backward"


async def test_truncated_when_limit_is_reached() -> None:
    client = client_returning(recorded("loki_payments_errors.json"))

    assert (await loki_query(client, LOKI, "{}", limit=3, now=NOW)).truncated
    assert not (await loki_query(client, LOKI, "{}", limit=30, now=NOW)).truncated


async def test_bad_logql_becomes_tool_error() -> None:
    body = (FIXTURES / "loki_bad_query.txt").read_text()
    client = client_returning(httpx.Response(400, text=body))

    with pytest.raises(ToolError, match="invalid LogQL: parse error"):
        await loki_query(client, LOKI, '{service="payments"', now=NOW)


async def test_metric_query_is_rejected() -> None:
    body = {"status": "success", "data": {"resultType": "matrix", "result": []}}
    client = client_returning(httpx.Response(200, json=body))

    with pytest.raises(ToolError, match="only log queries"):
        await loki_query(client, LOKI, 'count_over_time({service="orders"}[1m])', now=NOW)


async def test_server_error_is_not_a_tool_error() -> None:
    # An outage isn't something the model can fix by rewriting its query.
    client = client_returning(httpx.Response(503, text="unavailable"))

    with pytest.raises(httpx.HTTPStatusError):
        await loki_query(client, LOKI, '{service="orders"}', now=NOW)


ASYNC_TRACEBACK = """Traceback (most recent call last):
  File "/venv/site-packages/orders_service/db.py", line 39, in acquire
    conn = await pool.acquire(timeout=timeout_s)
  File "/venv/site-packages/asyncpg/connect_utils.py", line 1092, in _connect_addr
    return await __connect_addr(params, True, *args)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/usr/local/lib/python3.12/asyncio/base_events.py", line 905, in getaddrinfo
    return await self.run_in_executor(
  File "/usr/local/lib/python3.12/socket.py", line 978, in getaddrinfo
    for res in _socket.getaddrinfo(host, port, family, type, proto, flags):
socket.gaierror: [Errno -2] Name or service not known"""


def test_traceback_keeps_library_frames_above_stdlib_plumbing() -> None:
    line = json.dumps({"msg": "unhandled exception", "exc": ASYNC_TRACEBACK})

    exc = json.loads(_compact(line))["exc"]

    # The database driver frame says what failed; the asyncio/socket frames don't.
    assert "asyncpg/connect_utils.py:1092 in _connect_addr" in exc
    assert "orders_service/db.py:39 in acquire" in exc
    assert "base_events.py" not in exc
    assert exc.endswith("socket.gaierror: [Errno -2] Name or service not known")
