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


SCENARIOS: dict[str, Scenario] = {
    s.name: s
    for s in [
        Scenario(
            name="bad-deploy-payments",
            description="payments 1.4.0 makes `currency` required; ~30% of checkouts fail",
            calls=[
                AdminCall("payments", "/admin/release", {"version": "1.4.0"}),
                AdminCall("payments", "/admin/chaos", {"strict_currency": True}),
            ],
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
            calls=[AdminCall("orders", "/admin/chaos", {"slow_query_ms": 1500})],
        ),
        Scenario(
            name="slow-payment-provider",
            description="the external payment provider adds 2.5s latency; orders times out",
            calls=[AdminCall("payments", "/admin/chaos", {"provider_latency_ms": 2500})],
        ),
    ]
}
