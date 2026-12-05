import logging
from time import perf_counter
from typing import Any

import httpx

from sandbox_common.logs import request_id_var
from sandbox_common.metrics import downstream_request_duration_seconds, downstream_requests_total

logger = logging.getLogger("downstream")


class DownstreamError(Exception):
    def __init__(self, target: str, kind: str) -> None:
        super().__init__(f"{target} {kind}")
        self.target = target
        self.kind = kind  # "timeout" or "connection_error"


async def call_downstream(
    client: httpx.AsyncClient,
    target: str,
    method: str,
    url: str,
    *,
    timeout_s: float,
    json: Any = None,
) -> httpx.Response:
    """Call another service, forwarding the request id and recording metrics and logs."""
    headers = {}
    request_id = request_id_var.get()
    if request_id:
        headers["X-Request-ID"] = request_id

    start = perf_counter()
    try:
        response = await client.request(method, url, json=json, headers=headers, timeout=timeout_s)
    except httpx.TimeoutException as exc:
        _record(target, "timeout", start)
        logger.error(
            "downstream call timed out",
            extra={"target": target, "url": url, "timeout_s": timeout_s},
        )
        raise DownstreamError(target, "timeout") from exc
    except httpx.TransportError as exc:
        _record(target, "connection_error", start)
        logger.error(
            "downstream connection failed",
            extra={"target": target, "url": url, "error": type(exc).__name__},
        )
        raise DownstreamError(target, "connection_error") from exc

    outcome = "error" if response.status_code >= 500 else "ok"
    _record(target, outcome, start)
    if outcome == "error":
        logger.error(
            "downstream returned error",
            extra={"target": target, "url": url, "status": response.status_code},
        )
    return response


def _record(target: str, outcome: str, start: float) -> None:
    downstream_requests_total.labels(target=target, outcome=outcome).inc()
    downstream_request_duration_seconds.labels(target=target).observe(perf_counter() - start)
