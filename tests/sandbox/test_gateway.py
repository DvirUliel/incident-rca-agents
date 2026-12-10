"""Gateway tests with a fake orders service.

httpx.MockTransport answers the gateway's outgoing HTTP calls in-process, so these tests
check routing, validation, proxying and timeout handling without any real network.
"""

from collections.abc import Callable, Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from gateway_service.main import app
from sandbox_common.chaos import ChaosUpdate, chaos

CHECKOUT = {"customer_id": "cus_1", "amount": 20.0}


class FakeOrders:
    """Stands in for the orders service: records requests and answers with `handler`."""

    def __init__(self) -> None:
        self.received: list[httpx.Request] = []
        self.handler: Callable[[httpx.Request], httpx.Response] = lambda _: httpx.Response(
            201, json={"order_id": 7, "status": "paid"}
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.received.append(request)
        return self.handler(request)


@pytest.fixture
def orders() -> FakeOrders:
    return FakeOrders()


@pytest.fixture
def client(orders: FakeOrders) -> Iterator[TestClient]:
    chaos.reset()
    with TestClient(app) as test_client:
        # Replace the real HTTP client created in lifespan with one wired to the fake.
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(orders))
        yield test_client
    chaos.reset()


def test_checkout_proxies_orders_response(client: TestClient, orders: FakeOrders) -> None:
    response = client.post("/checkout", json=CHECKOUT)

    assert response.status_code == 201
    assert response.json() == {"order_id": 7, "status": "paid"}
    assert orders.received[0].url.path == "/orders"


def test_request_id_is_forwarded_downstream(client: TestClient, orders: FakeOrders) -> None:
    client.post("/checkout", json=CHECKOUT, headers={"X-Request-ID": "trace-me"})

    assert orders.received[0].headers["X-Request-ID"] == "trace-me"


def test_invalid_checkout_never_reaches_orders(client: TestClient, orders: FakeOrders) -> None:
    response = client.post("/checkout", json={"customer_id": "", "amount": -5})

    assert response.status_code == 422
    assert orders.received == []


def test_non_json_error_from_orders_is_passed_through(
    client: TestClient, orders: FakeOrders
) -> None:
    orders.handler = lambda _: httpx.Response(500, text="Internal Server Error")

    response = client.post("/checkout", json=CHECKOUT)

    assert response.status_code == 500
    assert response.text == "Internal Server Error"


def test_orders_timeout_becomes_504(client: TestClient, orders: FakeOrders) -> None:
    def too_slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=request)

    orders.handler = too_slow

    response = client.post("/checkout", json=CHECKOUT)

    assert response.status_code == 504
    assert response.json()["detail"] == "orders timeout"


def test_orders_unreachable_becomes_502(client: TestClient, orders: FakeOrders) -> None:
    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    orders.handler = refused

    assert client.post("/checkout", json=CHECKOUT).status_code == 502


def test_bad_config_overrides_the_orders_timeout(client: TestClient, orders: FakeOrders) -> None:
    client.post("/checkout", json=CHECKOUT)
    chaos.update(ChaosUpdate(orders_timeout_ms=100))
    client.post("/checkout", json=CHECKOUT)

    timeouts = [r.extensions["timeout"]["read"] for r in orders.received]
    assert timeouts == [5.0, 0.1]


def test_release_2_5_0_rejects_checkouts_without_currency(
    client: TestClient, orders: FakeOrders
) -> None:
    chaos.update(ChaosUpdate(require_currency=True))

    without = client.post("/checkout", json=CHECKOUT)
    with_currency = client.post("/checkout", json={**CHECKOUT, "currency": "EUR"})

    assert without.status_code == 422
    assert with_currency.status_code == 201
    assert len(orders.received) == 1


def test_bad_config_changes_the_lookup_path(client: TestClient, orders: FakeOrders) -> None:
    chaos.update(ChaosUpdate(orders_lookup_prefix="/v2"))
    client.get("/orders/7")

    assert orders.received[0].url.path == "/v2/orders/7"
