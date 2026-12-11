import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter
from typing import Literal

import asyncpg
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sandbox_common.app import create_app
from sandbox_common.chaos import chaos
from sandbox_common.downstream import call_downstream

from orders_service.config import OrdersSettings
from orders_service.db import PoolExhaustedError, acquire, register_pool_metrics
from orders_service.migrations import migrate

logger = logging.getLogger("orders")
settings = OrdersSettings()

# Release 3.9.0's history cache: keyed by order id and never evicted, so it only grows.
_history_cache: dict[int, bytes] = {}
chaos.on_reset(_history_cache.clear)

OrderStatus = Literal["pending", "paid", "payment_failed"]


class OrderIn(BaseModel):
    customer_id: str = Field(min_length=1)
    amount: float = Field(gt=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)


class Order(BaseModel):
    order_id: int
    customer_id: str
    amount: float
    currency: str | None
    status: OrderStatus
    charge_id: str | None


# Orders' own view of the payments API. Services don't import each other's code; in a
# bigger company this would come from a generated client or a shared API schema.
class ChargeRequest(BaseModel):
    order_id: int
    amount: float
    currency: str | None = None


class ChargeResponse(BaseModel):
    charge_id: str


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    pool = await asyncpg.create_pool(
        settings.database_url, min_size=settings.pool_min_size, max_size=settings.pool_max_size
    )
    async with pool.acquire() as conn:
        await migrate(conn)
    register_pool_metrics(pool)
    app.state.pool = pool
    app.state.http = httpx.AsyncClient()
    yield
    await app.state.http.aclose()
    await pool.close()


app = create_app("orders", settings, lifespan=lifespan)


@app.exception_handler(PoolExhaustedError)
async def pool_exhausted_handler(request: Request, exc: PoolExhaustedError) -> JSONResponse:
    return JSONResponse({"detail": "database unavailable"}, status_code=503)


@app.post("/orders", status_code=201)
async def create_order(order: OrderIn, request: Request) -> Order:
    pool: asyncpg.Pool = request.app.state.pool

    async with acquire(pool, settings.pool_acquire_timeout_s) as conn:
        await customer_history(conn, order.customer_id)
        order_id: int = await conn.fetchval(
            "INSERT INTO orders (customer_id, amount, currency, status) "
            "VALUES ($1, $2, $3, 'pending') RETURNING id",
            order.customer_id,
            order.amount,
            order.currency,
        )
    if chaos.state.leak_kb_per_order:
        # Filled with data, not bytes(n): zeroed memory from calloc isn't counted in RSS.
        _history_cache[order_id] = b"h" * (chaos.state.leak_kb_per_order * 1024)
    # The connection goes back to the pool before calling payments, so a slow payments
    # service can't also tie up the database.
    if chaos.state.analytics_errors:
        # Non-critical: the order goes on without it. Noisy errors that don't hurt anyone.
        logger.error(
            "failed to publish order event to analytics",
            extra={"order_id": order_id, "event": "order.created", "error": "broker unavailable"},
        )

    # Release 3.11.0 switched to minor units (cents), but payments still expects whole units.
    amount = order.amount * 100 if chaos.state.amount_in_cents else order.amount
    charge = ChargeRequest(order_id=order_id, amount=amount, currency=order.currency)
    if chaos.state.duplicate_charge_calls:
        # Release 3.12.0's refactor left the old charge call in place: every order is
        # charged twice, and only the second response is used.
        await charge_payments(request, charge)
    response = await charge_payments(request, charge)

    if response.status_code != 200:
        await set_status(pool, order_id, "payment_failed")
        logger.error(
            "payment failed",
            extra={"order_id": order_id, "payments_status": response.status_code},
        )
        raise HTTPException(
            status_code=502, detail={"error": "payment_failed", "order_id": order_id}
        )

    charge_id = ChargeResponse.model_validate(response.json()).charge_id
    await set_status(pool, order_id, "paid", charge_id)
    logger.info("order paid", extra={"order_id": order_id, "charge_id": charge_id})
    return Order(
        order_id=order_id,
        customer_id=order.customer_id,
        amount=order.amount,
        currency=order.currency,
        status="paid",
        charge_id=charge_id,
    )


@app.get("/orders/{order_id}")
async def get_order(order_id: int, request: Request) -> Order:
    async with acquire(request.app.state.pool, settings.pool_acquire_timeout_s) as conn:
        row = await conn.fetchrow(
            "SELECT id, customer_id, amount, currency, status, charge_id FROM orders WHERE id = $1",
            order_id,
        )
        if row is not None:
            await related_orders(conn, row["customer_id"])
    if row is None:
        raise HTTPException(status_code=404, detail="order not found")
    return Order(
        order_id=row["id"],
        customer_id=row["customer_id"],
        amount=float(row["amount"]),
        currency=row["currency"],
        status=row["status"],
        charge_id=row["charge_id"],
    )


@app.get("/readyz", include_in_schema=False)
async def readyz(request: Request) -> dict[str, str]:
    """Ready = can actually reach the database, unlike /healthz which only means "process is up"."""
    async with acquire(request.app.state.pool, settings.pool_acquire_timeout_s) as conn:
        await conn.fetchval("SELECT 1")
    return {"status": "ready"}


async def customer_history(conn: asyncpg.Connection, customer_id: str) -> int:
    """Count the customer's recent orders (a basic fraud check before creating a new one)."""
    start = perf_counter()
    count: int = await conn.fetchval(
        "SELECT count(*) FROM orders "
        "WHERE customer_id = $1 AND created_at > now() - interval '30 days'",
        customer_id,
    )
    if chaos.state.slow_query_ms:
        # Simulates the query degrading (e.g. a dropped index); it holds the connection meanwhile.
        await conn.execute("SELECT pg_sleep($1)", chaos.state.slow_query_ms / 1000)

    duration = perf_counter() - start
    if duration > settings.slow_query_threshold_s:
        logger.warning(
            "slow query",
            extra={"query": "customer_order_history", "duration_ms": round(duration * 1000)},
        )
    return count


async def related_orders(conn: asyncpg.Connection, customer_id: str) -> int:
    """Release 3.10.0: count the customer's other orders to show next to the one looked up."""
    if not chaos.state.lookup_slow_ms:
        return 0
    start = perf_counter()
    count: int = await conn.fetchval(
        "SELECT count(*) FROM orders WHERE customer_id = $1", customer_id
    )
    # Simulates the new query scanning the whole table (no index on customer_id alone).
    await conn.execute("SELECT pg_sleep($1)", chaos.state.lookup_slow_ms / 1000)
    duration = perf_counter() - start
    if duration > settings.slow_query_threshold_s:
        logger.warning(
            "slow query",
            extra={"query": "related_orders", "duration_ms": round(duration * 1000)},
        )
    return count


async def charge_payments(request: Request, charge: ChargeRequest) -> httpx.Response:
    return await call_downstream(
        request.app.state.http,
        "payments",
        "POST",
        f"{settings.payments_url}/charge",
        timeout_s=payments_timeout_s(),
        json=charge.model_dump(exclude_none=True),
    )


def payments_timeout_s() -> float:
    # A bad config rollout can override the configured timeout.
    override_ms = chaos.state.payments_timeout_ms
    return override_ms / 1000 if override_ms else settings.payments_timeout_s


async def set_status(
    pool: asyncpg.Pool, order_id: int, status: OrderStatus, charge_id: str | None = None
) -> None:
    async with acquire(pool, settings.pool_acquire_timeout_s) as conn:
        await conn.execute(
            "UPDATE orders SET status = $2, charge_id = $3 WHERE id = $1",
            order_id,
            status,
            charge_id,
        )
