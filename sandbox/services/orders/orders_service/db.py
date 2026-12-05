import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter

import asyncpg
from prometheus_client import Counter, Gauge, Histogram

logger = logging.getLogger("orders.db")

pool_acquire_seconds = Histogram(
    "db_pool_acquire_seconds",
    "Time spent waiting for a DB connection",
    buckets=(0.001, 0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0),
)
pool_acquire_timeouts_total = Counter(
    "db_pool_acquire_timeouts_total",
    "Requests that gave up waiting for a DB connection",
)
pool_size = Gauge("db_pool_size", "Max connections in the pool")
pool_in_use = Gauge("db_pool_connections_in_use", "Connections currently checked out")


class PoolExhaustedError(Exception):
    pass


def register_pool_metrics(pool: asyncpg.Pool) -> None:
    # Gauges read the pool when Prometheus scrapes, so they're always current.
    pool_size.set_function(lambda: pool.get_max_size())
    pool_in_use.set_function(lambda: pool.get_size() - pool.get_idle_size())


@asynccontextmanager
async def acquire(pool: asyncpg.Pool, timeout_s: float) -> AsyncIterator[asyncpg.Connection]:
    """Borrow a connection, giving up after timeout_s instead of queueing forever."""
    start = perf_counter()
    try:
        conn = await pool.acquire(timeout=timeout_s)
    except TimeoutError as exc:
        pool_acquire_timeouts_total.inc()
        logger.error(
            "db pool exhausted: timed out waiting for a connection",
            extra={"pool_max": pool.get_max_size(), "timeout_s": timeout_s},
        )
        raise PoolExhaustedError from exc
    pool_acquire_seconds.observe(perf_counter() - start)
    try:
        yield conn
    finally:
        await pool.release(conn)
