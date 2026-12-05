import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.routing import Match

from sandbox_common.chaos import router as chaos_router
from sandbox_common.config import ServiceSettings
from sandbox_common.downstream import DownstreamError
from sandbox_common.logs import request_id_var, setup_logging
from sandbox_common.metrics import http_request_duration_seconds, http_requests_total
from sandbox_common.release import release

logger = logging.getLogger("http")

# Infrastructure routes aren't part of the service's traffic, so they aren't logged or measured.
_UNOBSERVED_PREFIXES = ("/metrics", "/healthz", "/readyz", "/admin")

Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


def create_app(
    service: str, settings: ServiceSettings, lifespan: Lifespan | None = None
) -> FastAPI:
    """FastAPI app with the logging, metrics, health and chaos wiring every service shares."""
    release.init(settings.service_version)
    setup_logging(service, lambda: release.version, settings.log_level)

    app = FastAPI(title=service, lifespan=lifespan)
    app.include_router(chaos_router)
    app.middleware("http")(_observe)
    app.add_exception_handler(DownstreamError, _downstream_error_handler)  # type: ignore[arg-type]

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


async def _observe(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    if request.url.path.startswith(_UNOBSERVED_PREFIXES):
        return await call_next(request)

    request_id = request.headers.get("x-request-id") or uuid4().hex[:16]
    token = request_id_var.set(request_id)
    start = perf_counter()
    try:
        try:
            response = await call_next(request)
        except Exception:
            # Unhandled bug in a handler: log the traceback (this is the evidence) and return 500.
            logger.exception("unhandled exception", extra={"path": request.url.path})
            response = JSONResponse({"detail": "internal server error"}, status_code=500)

        duration = perf_counter() - start
        route = _route_template(request)
        status = response.status_code
        http_requests_total.labels(request.method, route, str(status)).inc()
        http_request_duration_seconds.labels(request.method, route).observe(duration)

        log = logger.error if status >= 500 else logger.info
        log(
            "request completed",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": status,
                "duration_ms": round(duration * 1000, 1),
            },
        )
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        request_id_var.reset(token)


def _route_template(request: Request) -> str:
    for route in request.app.router.routes:
        match, _ = route.matches(request.scope)
        if match == Match.FULL:
            return str(getattr(route, "path", "unknown"))
    return "unmatched"


async def _downstream_error_handler(request: Request, exc: DownstreamError) -> JSONResponse:
    status = 504 if exc.kind == "timeout" else 502
    return JSONResponse({"detail": f"{exc.target} {exc.kind}"}, status_code=status)
