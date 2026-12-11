"""Orders integration tests against a real Postgres.

Orders' interesting behaviour lives in the database (migrations, the connection pool,
pool exhaustion), and faking asyncpg would test the fake, not the code. So these tests
use a throwaway `orders_test` database on the sandbox Postgres, and a fake payments
service via httpx.MockTransport. They're skipped if Postgres isn't running.
"""

import asyncio
import json
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor

import asyncpg
import httpx
import pytest
from fastapi.testclient import TestClient
from orders_service import main
from orders_service.migrations import migrate
from sandbox_common.chaos import ChaosUpdate, chaos

pytestmark = pytest.mark.integration

ADMIN_DSN = "postgresql://rca:rca@localhost:55432/rca"
TEST_DB_DSN = "postgresql://rca:rca@localhost:55432/orders_test"
ORDER = {"customer_id": "cus_1", "amount": 42.5, "currency": "EUR"}


async def _recreate_test_database() -> None:
    try:
        conn = await asyncpg.connect(ADMIN_DSN, timeout=2)
    except (OSError, asyncpg.PostgresError):
        pytest.skip("sandbox Postgres not running (docker compose up -d postgres)")
    try:
        await conn.execute("DROP DATABASE IF EXISTS orders_test WITH (FORCE)")
        await conn.execute("CREATE DATABASE orders_test")
    finally:
        await conn.close()


async def _fetch_statuses() -> list[str]:
    conn = await asyncpg.connect(TEST_DB_DSN)
    try:
        return [r["status"] for r in await conn.fetch("SELECT status FROM orders ORDER BY id")]
    finally:
        await conn.close()


class FakePayments:
    def __init__(self) -> None:
        self.handler: Callable[[httpx.Request], httpx.Response] = lambda _: httpx.Response(
            200, json={"charge_id": "ch_test", "status": "authorized", "currency": "EUR"}
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        return self.handler(request)


@pytest.fixture
def payments() -> FakePayments:
    return FakePayments()


@pytest.fixture
def client(payments: FakePayments, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    asyncio.run(_recreate_test_database())
    monkeypatch.setattr(main.settings, "database_url", TEST_DB_DSN)
    chaos.reset()
    with TestClient(main.app) as test_client:
        main.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(payments))
        yield test_client
    chaos.reset()


def test_create_and_fetch_order(client: TestClient) -> None:
    created = client.post("/orders", json=ORDER)
    assert created.status_code == 201
    order = created.json()
    assert order["status"] == "paid"
    assert order["charge_id"] == "ch_test"

    fetched = client.get(f"/orders/{order['order_id']}")
    assert fetched.status_code == 200
    assert fetched.json() == order


def test_unknown_order_is_404(client: TestClient) -> None:
    assert client.get("/orders/999999").status_code == 404


def test_payment_error_marks_order_failed(client: TestClient, payments: FakePayments) -> None:
    payments.handler = lambda _: httpx.Response(500, text="boom")

    response = client.post("/orders", json=ORDER)

    assert response.status_code == 502
    assert response.json()["detail"]["error"] == "payment_failed"
    assert asyncio.run(_fetch_statuses()) == ["payment_failed"]


def test_payment_timeout_returns_504_and_leaves_order_pending(
    client: TestClient, payments: FakePayments
) -> None:
    def too_slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=request)

    payments.handler = too_slow

    assert client.post("/orders", json=ORDER).status_code == 504
    assert asyncio.run(_fetch_statuses()) == ["pending"]


def test_bad_config_overrides_the_payments_timeout(
    client: TestClient, payments: FakePayments
) -> None:
    timeouts: list[float] = []

    def record(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json={"charge_id": "ch_test", "status": "authorized"})

    payments.handler = record
    client.post("/orders", json=ORDER)
    chaos.update(ChaosUpdate(payments_timeout_ms=80))
    client.post("/orders", json=ORDER)

    assert timeouts == [2.0, 0.08]


def test_release_3_10_0_makes_lookups_slow_and_logs_it(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    order_id = client.post("/orders", json=ORDER).json()["order_id"]
    chaos.update(ChaosUpdate(lookup_slow_ms=600))

    with caplog.at_level("WARNING"):
        response = client.get(f"/orders/{order_id}")

    assert response.status_code == 200
    slow = [r for r in caplog.records if r.getMessage() == "slow query"]
    assert getattr(slow[0], "query", None) == "related_orders"


def _record_charges(payments: FakePayments) -> list[dict[str, object]]:
    bodies: list[dict[str, object]] = []

    def record(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"charge_id": "ch_test", "status": "authorized"})

    payments.handler = record
    return bodies


def test_release_3_11_0_sends_amounts_in_cents(client: TestClient, payments: FakePayments) -> None:
    bodies = _record_charges(payments)
    chaos.update(ChaosUpdate(amount_in_cents=True))

    client.post("/orders", json=ORDER)

    assert bodies[0]["amount"] == 4250


def test_release_3_12_0_charges_every_order_twice(
    client: TestClient, payments: FakePayments
) -> None:
    bodies = _record_charges(payments)
    chaos.update(ChaosUpdate(duplicate_charge_calls=True))

    assert client.post("/orders", json=ORDER).status_code == 201
    assert len(bodies) == 2
    assert bodies[0] == bodies[1]


def test_analytics_errors_are_logged_but_orders_succeed(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    chaos.update(ChaosUpdate(analytics_errors=True))

    with caplog.at_level("ERROR"):
        response = client.post("/orders", json=ORDER)

    assert response.status_code == 201
    assert "failed to publish order event to analytics" in caplog.messages


def test_pool_exhaustion_returns_503(
    payments: FakePayments, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The scenario-2 mechanism: slow queries hold every connection, so others time out."""
    asyncio.run(_recreate_test_database())
    monkeypatch.setattr(main.settings, "database_url", TEST_DB_DSN)
    monkeypatch.setattr(main.settings, "pool_max_size", 1)
    monkeypatch.setattr(main.settings, "pool_acquire_timeout_s", 0.2)

    with TestClient(main.app) as client:
        main.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(payments))
        chaos.update(ChaosUpdate(slow_query_ms=800))
        try:
            with ThreadPoolExecutor(max_workers=3) as pool:
                statuses = sorted(
                    r.status_code
                    for r in pool.map(lambda _: client.post("/orders", json=ORDER), range(3))
                )
        finally:
            chaos.reset()

    assert statuses[0] == 201  # one request got the only connection
    assert 503 in statuses  # the others gave up waiting


def test_memory_leak_grows_per_order_and_reset_frees_it(client: TestClient) -> None:
    chaos.update(ChaosUpdate(leak_kb_per_order=4))
    for _ in range(3):
        client.post("/orders", json=ORDER)
    assert sum(map(len, main._history_cache.values())) == 3 * 4 * 1024

    client.post("/admin/reset")

    assert main._history_cache == {}


def test_migrations_are_idempotent() -> None:
    asyncio.run(_recreate_test_database())

    async def run_twice() -> tuple[list[str], list[str]]:
        conn = await asyncpg.connect(TEST_DB_DSN)
        try:
            return await migrate(conn), await migrate(conn)
        finally:
            await conn.close()

    first, second = asyncio.run(run_twice())
    assert first == ["001_create_orders"]
    assert second == []
