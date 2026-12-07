from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class AdminCall:
    service: str
    path: str  # e.g. "/admin/chaos"
    body: dict[str, Any]


@dataclass(frozen=True)
class Deploy:
    service: str
    version: str
    author: str
    message: str
    diff_file: str


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    calls: list[AdminCall] = field(default_factory=list)
    deploy: Deploy | None = None
    # Compose services to stop, for infrastructure failures (reset starts them again).
    stop: list[str] = field(default_factory=list)


def _chaos(service: str, **flags: Any) -> AdminCall:
    return AdminCall(service, "/admin/chaos", flags)


def _release(service: str, version: str) -> AdminCall:
    return AdminCall(service, "/admin/release", {"version": version})


SLOW_PROVIDER = _chaos("payments", provider_latency_ms=2500)
SLOW_QUERY = _chaos("orders", slow_query_ms=1500)

SCENARIOS: dict[str, Scenario] = {
    s.name: s
    for s in [
        Scenario(
            name="bad-deploy-payments",
            description="payments 1.4.0 makes `currency` required; ~30% of checkouts fail",
            calls=[_release("payments", "1.4.0"), _chaos("payments", strict_currency=True)],
            deploy=Deploy(
                service="payments",
                version="1.4.0",
                author="maya.k",
                message="Require explicit currency for provider API v2",
                diff_file="payments-1.4.0.diff",
            ),
        ),
        Scenario(
            name="db-pool-exhaustion",
            description="orders' customer history query slows to 1.5s and drains the DB pool",
            calls=[SLOW_QUERY],
        ),
        Scenario(
            name="slow-payment-provider",
            description="the external payment provider adds 2.5s latency; orders times out",
            calls=[SLOW_PROVIDER],
        ),
        Scenario(
            name="slow-payment-provider-mild",
            description="the payment provider adds 1.2s: checkouts are slow but don't fail",
            calls=[_chaos("payments", provider_latency_ms=1200)],
        ),
        Scenario(
            name="payment-provider-errors",
            description="the payment provider fails 40% of charges",
            calls=[_chaos("payments", provider_error_rate=0.4)],
        ),
        Scenario(
            name="memory-leak-orders",
            description="orders 3.9.0 caches order history in memory and never evicts it",
            calls=[_release("orders", "3.9.0"), _chaos("orders", leak_kb_per_order=128)],
            deploy=Deploy(
                service="orders",
                version="3.9.0",
                author="noam.r",
                message="Cache customer order history to cut DB load",
                diff_file="orders-3.9.0.diff",
            ),
        ),
        Scenario(
            name="gateway-timeout-config",
            description="gateway 2.4.0 lowers the orders timeout to 100ms; ~30% of checkouts 504",
            calls=[_release("gateway", "2.4.0"), _chaos("gateway", orders_timeout_ms=100)],
            deploy=Deploy(
                service="gateway",
                version="2.4.0",
                author="lior.s",
                message="Fail fast: lower orders timeout",
                diff_file="gateway-2.4.0.diff",
            ),
        ),
        Scenario(
            name="postgres-down",
            description="the Postgres container stops; orders can't reach its database",
            stop=["postgres"],
        ),
        Scenario(
            name="slow-provider-with-harmless-deploy",
            description="red herring: a log-format deploy of gateway lands as the provider slows",
            calls=[_release("gateway", "2.3.2"), SLOW_PROVIDER],
            deploy=Deploy(
                service="gateway",
                version="2.3.2",
                author="lior.s",
                message="Shorter access log lines",
                diff_file="gateway-2.3.2.diff",
            ),
        ),
        Scenario(
            name="pool-exhaustion-with-noise",
            description="red herring: payments logs a deprecation warning per charge during "
            "orders' pool exhaustion",
            calls=[SLOW_QUERY, _chaos("payments", deprecation_warnings=True)],
        ),
    ]
}
