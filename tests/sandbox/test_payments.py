from collections.abc import Iterator
from time import perf_counter

import pytest
from fastapi.testclient import TestClient
from payments_service.main import app, provider_rate_limit, settings
from sandbox_common.chaos import chaos
from sandbox_common.release import release

CHARGE = {"order_id": 1, "amount": 10}


@pytest.fixture
def client() -> Iterator[TestClient]:
    chaos.reset()
    release.reset()
    with TestClient(app) as test_client:
        yield test_client
    chaos.reset()
    release.reset()


def test_charge_defaults_currency_to_usd(client: TestClient) -> None:
    response = client.post("/charge", json=CHARGE)
    assert response.status_code == 200
    assert response.json()["currency"] == "USD"
    assert response.json()["charge_id"].startswith("ch_")


def test_charge_normalises_currency(client: TestClient) -> None:
    response = client.post("/charge", json={**CHARGE, "currency": "eur"})
    assert response.json()["currency"] == "EUR"


@pytest.mark.parametrize(
    "body", [{"order_id": 1, "amount": 0}, {"order_id": 1, "amount": 5, "currency": "EURO"}, {}]
)
def test_invalid_requests_are_rejected(client: TestClient, body: dict[str, object]) -> None:
    assert client.post("/charge", json=body).status_code == 422


def test_bad_release_fails_only_without_currency(client: TestClient) -> None:
    client.put("/admin/chaos", json={"strict_currency": True})

    assert client.post("/charge", json={**CHARGE, "currency": "EUR"}).status_code == 200
    assert client.post("/charge", json=CHARGE).status_code == 500


def test_bad_release_logs_the_traceback(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    client.put("/admin/chaos", json={"strict_currency": True})
    with caplog.at_level("ERROR"):
        client.post("/charge", json=CHARGE)

    tracebacks = [r for r in caplog.records if r.exc_info]
    assert tracebacks
    assert isinstance(tracebacks[0].exc_info[1], AttributeError)  # type: ignore[index]


def test_provider_errors_become_502_and_are_logged(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    client.put("/admin/chaos", json={"provider_error_rate": 1.0})
    with caplog.at_level("ERROR"):
        response = client.post("/charge", json=CHARGE)

    assert response.status_code == 502
    assert "payment provider returned an error" in caplog.messages
    assert "payment_provider_errors_total 1.0" in client.get("/metrics").text


def test_deprecation_warnings_are_noise_only(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    client.put("/admin/chaos", json={"deprecation_warnings": True})
    with caplog.at_level("WARNING"):
        response = client.post("/charge", json=CHARGE)

    assert response.status_code == 200
    assert any("deprecated" in m for m in caplog.messages)


def test_reset_restores_healthy_state(client: TestClient) -> None:
    client.put("/admin/chaos", json={"strict_currency": True, "provider_latency_ms": 500})
    client.put("/admin/release", json={"version": "1.4.0"})

    body = client.post("/admin/reset").json()

    assert body["version"] == release.base_version
    assert client.get("/admin/chaos").json()["strict_currency"] is False


def test_release_updates_build_info_metric(client: TestClient) -> None:
    client.put("/admin/release", json={"version": "9.9.9"})
    metrics = client.get("/metrics").text
    assert 'build_info{version="9.9.9"} 1.0' in metrics


def test_request_id_is_returned(client: TestClient) -> None:
    response = client.post("/charge", json=CHARGE, headers={"X-Request-ID": "req-1"})
    assert response.headers["X-Request-ID"] == "req-1"


def test_admin_calls_never_appear_in_logs_or_metrics(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    # Answer isolation: agents read logs and metrics, so fault injection must leave no trace there.
    with caplog.at_level("INFO"):
        client.put("/admin/chaos", json={"strict_currency": True})
        client.get("/admin/chaos")
        client.post("/admin/reset")

    assert not [r for r in caplog.records if "/admin" in str(getattr(r, "path", ""))]
    assert "/admin" not in client.get("/metrics").text


def test_wrong_api_key_rejects_every_charge(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    client.put("/admin/chaos", json={"provider_auth_error": True})
    with caplog.at_level("ERROR"):
        responses = [client.post("/charge", json=CHARGE) for _ in range(3)]

    assert {r.status_code for r in responses} == {502}
    assert "payment provider rejected the request: invalid API key" in caplog.messages


def test_fraud_check_adds_time_outside_the_provider_call(client: TestClient) -> None:
    client.put("/admin/chaos", json={"fraud_check_ms": 100})

    start = perf_counter()
    response = client.post("/charge", json=CHARGE)

    assert response.status_code == 200
    assert perf_counter() - start >= 0.1


def test_charges_over_the_single_charge_limit_are_rejected_and_logged(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("WARNING"):
        response = client.post("/charge", json={**CHARGE, "amount": settings.max_charge_amount + 1})

    assert response.status_code == 422
    assert "charge rejected: amount exceeds single-charge limit" in caplog.messages


def test_provider_rate_limit_rejects_bursts_beyond_the_allowance(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("ERROR"):
        statuses = [client.post("/charge", json=CHARGE).status_code for _ in range(20)]

    # Normal latency is too short to refill much, so the burst allowance runs out.
    assert statuses[: settings.provider_rate_burst] == [200] * settings.provider_rate_burst
    assert 502 in statuses
    assert "payment provider rate limited the request" in caplog.messages


def test_rate_limit_refills_on_reset(client: TestClient) -> None:
    for _ in range(settings.provider_rate_burst):
        assert provider_rate_limit.allow()
    client.post("/admin/reset")
    assert provider_rate_limit.allow()


def test_connection_per_charge_adds_latency_outside_the_provider_metric(
    client: TestClient,
) -> None:
    client.put("/admin/chaos", json={"provider_connect_ms": 300})
    start = perf_counter()
    assert client.post("/charge", json=CHARGE).status_code == 200
    elapsed = perf_counter() - start

    assert elapsed >= 0.3
    # Every provider call so far is still in the fast buckets: the metric doesn't see the wait.
    metrics = dict(
        line.rsplit(" ", 1) for line in client.get("/metrics").text.splitlines() if " " in line
    )
    fast = metrics['payment_provider_duration_seconds_bucket{le="0.25"}']
    assert fast == metrics["payment_provider_duration_seconds_count"]
