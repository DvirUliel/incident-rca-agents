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
    # Recorded in this order with the same timestamp, like services shipped in one release train.
    deploys: list[Deploy] = field(default_factory=list)
    # Compose services to stop, for infrastructure failures (reset starts them again).
    stop: list[str] = field(default_factory=list)
    # SQL that a "maintenance job" runs in the background on the orders database (reset ends it).
    db_job: str | None = None


def _chaos(service: str, **flags: Any) -> AdminCall:
    return AdminCall(service, "/admin/chaos", flags)


def _release(service: str, version: str) -> AdminCall:
    return AdminCall(service, "/admin/release", {"version": version})


def _deploy(service: str, version: str, author: str, message: str) -> Deploy:
    return Deploy(service, version, author, message, f"{service}-{version}.diff")


SLOW_PROVIDER = _chaos("payments", provider_latency_ms=2500)
SLOW_QUERY = _chaos("orders", slow_query_ms=1500)


# Held-out scenarios (D46): written before any agent ran on them, and never used for tuning.
HELD_OUT = [
    Scenario(
        name="orders-down",
        description="the orders container stops; the gateway can't reach it",
        stop=["orders"],
    ),
    Scenario(
        name="payments-down-after-orders-deploy",
        description="red herring: a harmless orders dependency bump lands, then payments stops",
        calls=[_release("orders", "3.8.1")],
        deploys=[_deploy("orders", "3.8.1", "noam.r", "Bump asyncpg to 0.30.0")],
        stop=["payments"],
    ),
    Scenario(
        name="slow-order-lookups",
        description="orders 3.10.0 adds a slow related-orders query to every order lookup",
        calls=[_release("orders", "3.10.0"), _chaos("orders", lookup_slow_ms=1200)],
        deploys=[_deploy("orders", "3.10.0", "dana.b", "Show related orders on order lookup")],
    ),
    Scenario(
        name="provider-key-rotation",
        description="payments 1.3.3 rotates to a wrong provider API key; every charge gets 401",
        calls=[_release("payments", "1.3.3"), _chaos("payments", provider_auth_error=True)],
        deploys=[_deploy("payments", "1.3.3", "maya.k", "Rotate payment provider API key")],
    ),
    Scenario(
        name="gateway-requires-currency",
        description="gateway 2.5.0 rejects checkouts without a currency (422): ~30% of traffic",
        calls=[_release("gateway", "2.5.0"), _chaos("gateway", require_currency=True)],
        deploys=[_deploy("gateway", "2.5.0", "lior.s", "Validate currency at the edge")],
    ),
    Scenario(
        name="payments-fraud-check-cpu",
        description="payments 1.5.0 adds CPU-bound fraud scoring that blocks its event loop",
        calls=[_release("payments", "1.5.0"), _chaos("payments", fraud_check_ms=200)],
        deploys=[_deploy("payments", "1.5.0", "maya.k", "Score charges for fraud before charging")],
    ),
    Scenario(
        name="orders-payments-timeout-config",
        description="orders 3.8.2 cuts its payments timeout from 2s to 80ms; many charges time out",
        calls=[_release("orders", "3.8.2"), _chaos("orders", payments_timeout_ms=80)],
        deploys=[_deploy("orders", "3.8.2", "noam.r", "Fail faster when payments is slow")],
    ),
    Scenario(
        name="gateway-lookup-route-config",
        description="gateway 2.4.1 sends order lookups to /v2/orders, which orders doesn't serve",
        calls=[_release("gateway", "2.4.1"), _chaos("gateway", orders_lookup_prefix="/v2")],
        deploys=[_deploy("gateway", "2.4.1", "lior.s", "Route order lookups to orders API v2")],
    ),
    Scenario(
        name="orders-table-lock",
        description="a maintenance job holds a lock on the orders table; inserts wait, pool drains",
        db_job="BEGIN; LOCK TABLE orders IN SHARE MODE; SELECT pg_sleep(900);",
    ),
    Scenario(
        name="provider-errors-with-payments-deploy",
        description="red herring: a harmless payments metrics deploy lands as the provider fails "
        "25% of charges",
        calls=[_release("payments", "1.3.4"), _chaos("payments", provider_error_rate=0.25)],
        deploys=[_deploy("payments", "1.3.4", "maya.k", "Add charge amount histogram")],
    ),
]


# Hard scenarios (D48): built so the first plausible story is wrong. The real cause hides
# among decoys (several deploys, unrelated errors, a second anomaly) and confirming it needs
# evidence from more than one source. Written and checked before any agent ran on them.
HARD = [
    Scenario(
        name="release-train-amount-units",
        description="three services ship together; orders 3.11.0 sends amounts in cents, so "
        "payments rejects big charges and overcharges the rest",
        calls=[
            _release("orders", "3.11.0"),
            _release("payments", "1.6.0"),
            _release("gateway", "2.6.0"),
            _chaos("orders", amount_in_cents=True),
        ],
        deploys=[
            _deploy("orders", "3.11.0", "dana.b", "Move money handling to integer minor units"),
            _deploy("payments", "1.6.0", "maya.k", "Send idempotency keys with provider charges"),
            _deploy("gateway", "2.6.0", "lior.s", "Upgrade httpx to 0.28"),
        ],
    ),
    Scenario(
        name="duplicate-charge-calls",
        description="orders 3.12.0 calls payments twice per order; the doubled traffic hits the "
        "provider's rate limit, which looks like a provider outage",
        calls=[
            _release("orders", "3.12.0"),
            _release("payments", "1.6.2"),
            _chaos("orders", duplicate_charge_calls=True),
        ],
        deploys=[
            _deploy("orders", "3.12.0", "noam.r", "Move the payments client into its own module"),
            _deploy("payments", "1.6.2", "maya.k", "Upgrade payment provider SDK to 4.2"),
        ],
    ),
    Scenario(
        name="provider-slow-with-slow-queries",
        description="the provider slows to about 2s, so many charges time out; an orders query "
        "also slows a little at the same time, a side issue",
        calls=[_chaos("payments", provider_latency_ms=1950), _chaos("orders", slow_query_ms=550)],
    ),
    Scenario(
        name="provider-errors-in-noise",
        description="the provider fails 20% of charges while orders floods its logs with "
        "harmless analytics errors and payments with deprecation warnings",
        calls=[
            _chaos("payments", provider_error_rate=0.2, deprecation_warnings=True),
            _chaos("orders", analytics_errors=True),
        ],
    ),
    Scenario(
        name="payments-connection-per-charge",
        description="payments 1.6.1 opens a new provider connection for every charge (+700ms), "
        "which the provider latency metric doesn't show; an orders logging deploy lands too",
        calls=[
            _release("payments", "1.6.1"),
            _release("orders", "3.11.2"),
            _chaos("payments", provider_connect_ms=700),
        ],
        deploys=[
            _deploy("payments", "1.6.1", "maya.k", "Use the provider's regional endpoint"),
            _deploy("orders", "3.11.2", "noam.r", "Add request id to payment failure logs"),
        ],
    ),
]

SCENARIOS: dict[str, Scenario] = {
    s.name: s
    for s in [
        Scenario(
            name="bad-deploy-payments",
            description="payments 1.4.0 makes `currency` required; ~30% of checkouts fail",
            calls=[_release("payments", "1.4.0"), _chaos("payments", strict_currency=True)],
            deploys=[
                Deploy(
                    service="payments",
                    version="1.4.0",
                    author="maya.k",
                    message="Require explicit currency for provider API v2",
                    diff_file="payments-1.4.0.diff",
                )
            ],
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
            deploys=[
                Deploy(
                    service="orders",
                    version="3.9.0",
                    author="noam.r",
                    message="Cache customer order history to cut DB load",
                    diff_file="orders-3.9.0.diff",
                )
            ],
        ),
        Scenario(
            name="gateway-timeout-config",
            description="gateway 2.4.0 lowers the orders timeout to 100ms; ~30% of checkouts 504",
            calls=[_release("gateway", "2.4.0"), _chaos("gateway", orders_timeout_ms=100)],
            deploys=[
                Deploy(
                    service="gateway",
                    version="2.4.0",
                    author="lior.s",
                    message="Fail fast: lower orders timeout",
                    diff_file="gateway-2.4.0.diff",
                )
            ],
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
            deploys=[
                Deploy(
                    service="gateway",
                    version="2.3.2",
                    author="lior.s",
                    message="Shorter access log lines",
                    diff_file="gateway-2.3.2.diff",
                )
            ],
        ),
        Scenario(
            name="pool-exhaustion-with-noise",
            description="red herring: payments logs a deprecation warning per charge during "
            "orders' pool exhaustion",
            calls=[SLOW_QUERY, _chaos("payments", deprecation_warnings=True)],
        ),
    ]
    + HELD_OUT
    + HARD
}
