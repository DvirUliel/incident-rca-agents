from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sandbox_common.app import create_app
from sandbox_common.chaos import chaos
from sandbox_common.downstream import call_downstream

from gateway_service.config import GatewaySettings

settings = GatewaySettings()

# Hop-by-hop and length headers are recomputed for our own response, so they're not copied.
_PASSTHROUGH_HEADERS = ("content-type",)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.http = httpx.AsyncClient()
    yield
    await app.state.http.aclose()


app = create_app("gateway", settings, lifespan=lifespan)


class CheckoutRequest(BaseModel):
    """Validated at the edge so malformed requests never reach internal services."""

    customer_id: str = Field(min_length=1)
    amount: float = Field(gt=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)


@app.post("/checkout")
async def checkout(body: CheckoutRequest, request: Request) -> Response:
    if chaos.state.require_currency and body.currency is None:
        # Release 2.5.0 behaviour: the edge now insists on a currency, but older mobile clients
        # never send one, so their checkouts are refused before reaching orders.
        raise HTTPException(status_code=422, detail="currency is required")
    upstream = await call_downstream(
        request.app.state.http,
        "orders",
        "POST",
        f"{settings.orders_url}/orders",
        timeout_s=orders_timeout_s(),
        json=body.model_dump(exclude_none=True),
    )
    return _proxy(upstream)


@app.get("/orders/{order_id}")
async def get_order(order_id: int, request: Request) -> Response:
    upstream = await call_downstream(
        request.app.state.http,
        "orders",
        "GET",
        f"{settings.orders_url}{chaos.state.orders_lookup_prefix}/orders/{order_id}",
        timeout_s=orders_timeout_s(),
    )
    return _proxy(upstream)


def orders_timeout_s() -> float:
    # A bad config rollout (gateway 2.4.0) can override the configured timeout.
    override_ms = chaos.state.orders_timeout_ms
    return override_ms / 1000 if override_ms else settings.orders_timeout_s


def _proxy(upstream: httpx.Response) -> Response:
    """Return the upstream response as-is. Never parses the body, so a non-JSON error page
    from orders (e.g. a crash) is passed through instead of crashing the gateway too."""
    headers = {k: v for k, v in upstream.headers.items() if k.lower() in _PASSTHROUGH_HEADERS}
    return Response(content=upstream.content, status_code=upstream.status_code, headers=headers)
