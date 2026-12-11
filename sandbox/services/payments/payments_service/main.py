import asyncio
import logging
import random
from time import monotonic, perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException, Request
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


class RateLimiter:
    """Token bucket, standing in for the rate limit the provider enforces on our account."""

    def __init__(self, rate_per_s: float, burst: int) -> None:
        self.rate_per_s = rate_per_s
        self.burst = burst
        self.refill()

    def refill(self) -> None:
        self._tokens = float(self.burst)
        self._updated = monotonic()

    def allow(self) -> bool:
        now = monotonic()
        self._tokens = min(self.burst, self._tokens + (now - self._updated) * self.rate_per_s)
        self._updated = now
        if self._tokens < 1:
            return False
        self._tokens -= 1
        return True


provider_rate_limit = RateLimiter(settings.provider_rate_limit_per_s, settings.provider_rate_burst)
chaos.on_reset(provider_rate_limit.refill)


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
    if request.amount > settings.max_charge_amount:
        logger.warning(
            "charge rejected: amount exceeds single-charge limit",
            extra={
                "order_id": request.order_id,
                "amount": request.amount,
                "limit": settings.max_charge_amount,
            },
        )
        raise HTTPException(status_code=422, detail="amount exceeds single-charge limit")
    if chaos.state.deprecation_warnings:
        logger.warning(
            "provider API v1 is deprecated and will be removed on 2027-03-01, migrate to v2",
            extra={"provider_api": "v1"},
        )
    if chaos.state.fraud_check_ms:
        score_fraud(chaos.state.fraud_check_ms / 1000)
    if chaos.state.provider_connect_ms:
        # Release 1.6.1 builds a new HTTP client per charge, so every charge pays for a fresh
        # TLS handshake. It happens before the provider call, so the provider latency metric
        # doesn't include it: only this service's own request duration shows it.
        await asyncio.sleep(chaos.state.provider_connect_ms / 1000)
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
    if not provider_rate_limit.allow():
        provider_errors_total.inc()
        logger.error(
            "payment provider rate limited the request",
            extra={"provider_status": 429, "provider_ms": round(delay * 1000)},
        )
        raise ProviderError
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
