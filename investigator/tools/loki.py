import json
import re
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import BaseModel

from investigator.tools.errors import ToolError

MAX_LINE_CHARS = 1000
# Frames kept from a traceback, counted from the end, outside the standard library.
TRACEBACK_FRAMES = 4
_FRAME = re.compile(r'^\s*File "(?P<path>[^"]+)", line (?P<line>\d+), in (?P<func>.+)$')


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
        record["exc"] = _compact_traceback(record["exc"])
    return json.dumps(record)[:MAX_LINE_CHARS]


def _compact_traceback(exc: str) -> str:
    """Keeps the exception and the last few frames of the service's own code and libraries.

    In async code the final frames are standard-library plumbing (asyncio, socket), while the
    frame that says what failed (a database driver, the service's handler) sits just above.
    """
    lines = [line for line in exc.splitlines() if line.strip().strip("^")]
    frames: list[str] = []
    for i, line in enumerate(lines):
        match = _FRAME.match(line)
        if match is None or "site-packages" not in match["path"]:
            continue
        path = match["path"].split("site-packages/")[-1]
        code = lines[i + 1].strip() if i + 1 < len(lines) and not _FRAME.match(lines[i + 1]) else ""
        frames.append(f"{path}:{match['line']} in {match['func']}: {code}")
    exception = next((line for line in reversed(lines) if not line.startswith(" ")), "")
    return "\n".join(["...", *frames[-TRACEBACK_FRAMES:], exception])
