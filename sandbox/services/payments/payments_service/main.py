import asyncio
import logging
import random
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Histogram
from pydantic import BaseModel, Field
from sandbox_common.app import create_app
from sandbox_common.chaos import chaos
from sandbox_common.metrics import LATENCY_BUCKETS

from payments_service.config import PaymentsSettings

logger = logging.getLogger("payments")
settings = PaymentsSettings()

provider_duration_seconds = Histogram(
    "payment_provider_duration_seconds",
    "Latency of the external payment provider",
    buckets=LATENCY_BUCKETS,
)

provider_errors_total = Counter(
    "payment_provider_errors_total", "Charges the external payment provider rejected with an error"
)

app = create_app("payments", settings)


class ProviderError(Exception):
    pass


@app.exception_handler(ProviderError)
async def provider_error_handler(request: Request, exc: ProviderError) -> JSONResponse:
    return JSONResponse({"detail": "payment provider error"}, status_code=502)


class ChargeRequest(BaseModel):
    order_id: int
    amount: float = Field(gt=0)
    # Optional for backwards compatibility: older mobile clients never send it.
    currency: str | None = Field(default=None, min_length=3, max_length=3)


class ChargeResponse(BaseModel):
    charge_id: str
    status: Literal["authorized"]
    currency: str


@app.post("/charge")
async def charge(request: ChargeRequest) -> ChargeResponse:
    currency = resolve_currency(request)
    if chaos.state.deprecation_warnings:
        logger.warning(
            "provider API v1 is deprecated and will be removed on 2027-03-01, migrate to v2",
            extra={"provider_api": "v1"},
        )
    if chaos.state.fraud_check_ms:
        score_fraud(chaos.state.fraud_check_ms / 1000)
    provider_s = await call_provider()

    charge_id = f"ch_{uuid4().hex[:12]}"
    logger.info(
        "charge authorized",
        extra={
            "charge_id": charge_id,
            "order_id": request.order_id,
            "amount": request.amount,
            "currency": currency,
            "provider_ms": round(provider_s * 1000),
        },
    )
    return ChargeResponse(charge_id=charge_id, status="authorized", currency=currency)


def resolve_currency(request: ChargeRequest) -> str:
    if chaos.state.strict_currency:
        # Release 1.4.0 behaviour: assumes currency is always present. It isn't for older
        # clients, so this raises AttributeError on None. The ignore is part of the planted
        # bug; strict mypy flags this line, which is how it should have been caught.
        return request.currency.upper()  # type: ignore[union-attr]
    return (request.currency or "USD").upper()


def score_fraud(cpu_s: float) -> None:
    """Release 1.5.0's fraud scoring: CPU-bound and synchronous, so it blocks the event loop and
    every other request in this process waits behind it."""
    end = perf_counter() + cpu_s
    while perf_counter() < end:
        pass


async def call_provider() -> float:
    """Simulate the round trip to the external payment provider."""
    delay = random.uniform(settings.provider_min_latency_s, settings.provider_max_latency_s)
    delay += chaos.state.provider_latency_ms / 1000
    await asyncio.sleep(delay)
    provider_duration_seconds.observe(delay)
    if chaos.state.provider_auth_error:
        provider_errors_total.inc()
        logger.error(
            "payment provider rejected the request: invalid API key",
            extra={"provider_status": 401, "provider_ms": round(delay * 1000)},
        )
        raise ProviderError
    if random.random() < chaos.state.provider_error_rate:
        provider_errors_total.inc()
        logger.error(
            "payment provider returned an error",
            extra={"provider_status": 503, "provider_ms": round(delay * 1000)},
        )
        raise ProviderError
    if delay > settings.slow_provider_threshold_s:
        logger.warning(
            "slow response from payment provider", extra={"provider_ms": round(delay * 1000)}
        )
    return delay
