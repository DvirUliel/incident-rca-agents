import json
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import BaseModel

from investigator.tools.errors import ToolError

MAX_LINE_CHARS = 800
# A Python traceback ends with the exception, so we keep its tail, not its head.
TRACEBACK_TAIL_LINES = 5


class LogLine(BaseModel):
    ts: datetime
    service: str
    line: str


class LogResult(BaseModel):
    query: str
    lines: list[LogLine]
    truncated: bool  # hit the limit, so more lines probably match


class _Stream(BaseModel):
    stream: dict[str, str]
    values: list[tuple[str, str]]


async def loki_query(
    client: httpx.AsyncClient,
    base_url: str,
    logql: str,
    minutes: int = 15,
    limit: int = 30,
    now: datetime | None = None,
) -> LogResult:
    end = now or datetime.now(UTC)
    start = end - timedelta(minutes=minutes)
    response = await client.get(
        f"{base_url}/loki/api/v1/query_range",
        params={
            "query": logql,
            "start": _to_ns(start),
            "end": _to_ns(end),
            "limit": limit,
            "direction": "backward",
        },
    )
    if response.status_code == 400:
        raise ToolError(f"invalid LogQL: {response.text.strip()}")
    response.raise_for_status()

    data = response.json()["data"]
    if data["resultType"] != "streams":
        raise ToolError("only log queries are supported here; use the metrics tools for numbers")

    streams = [_Stream.model_validate(item) for item in data["result"]]
    lines = [
        LogLine(
            ts=datetime.fromtimestamp(int(ts_ns) / 1e9, UTC),
            service=stream.stream.get("service", "unknown"),
            line=_compact(raw),
        )
        for stream in streams
        for ts_ns, raw in stream.values
    ]
    lines.sort(key=lambda line: line.ts, reverse=True)
    return LogResult(query=logql, lines=lines[:limit], truncated=len(lines) >= limit)


def _to_ns(moment: datetime) -> int:
    return int(moment.timestamp() * 1e9)


def _compact(raw: str) -> str:
    """Shortens one log line for the model: drops `ts` (already in LogLine), trims tracebacks."""
    try:
        record = json.loads(raw)
    except json.JSONDecodeError:
        return raw[:MAX_LINE_CHARS]
    if not isinstance(record, dict):
        return raw[:MAX_LINE_CHARS]

    record.pop("ts", None)
    if isinstance(record.get("exc"), str):
        frames = [ln for ln in record["exc"].splitlines() if ln.strip().strip("^")]
        record["exc"] = "...\n" + "\n".join(frames[-TRACEBACK_TAIL_LINES:])
    return json.dumps(record)[:MAX_LINE_CHARS]
