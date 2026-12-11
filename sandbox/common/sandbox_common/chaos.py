from collections.abc import Callable

from fastapi import APIRouter
from pydantic import BaseModel, Field

from sandbox_common.release import release


class ChaosState(BaseModel):
    # payments: extra delay from the (simulated) external payment provider
    provider_latency_ms: int = Field(default=0, ge=0)
    # payments: share of provider calls that fail
    provider_error_rate: float = Field(default=0, ge=0, le=1)
    # payments: behaviour of the buggy 1.4.0 release (currency becomes required)
    strict_currency: bool = False
    # payments: a harmless deprecation warning on every charge (a red herring)
    deprecation_warnings: bool = False
    # orders: the per-order history query becomes slow and holds its DB connection
    slow_query_ms: int = Field(default=0, ge=0)
    # orders: release 3.9.0 caches every order's history and never evicts (a memory leak)
    leak_kb_per_order: int = Field(default=0, ge=0)
    # gateway: a bad config rollout overrides the timeout to orders (0 = use the setting)
    orders_timeout_ms: int = Field(default=0, ge=0)
    # gateway: release 2.5.0 rejects checkouts without a currency (older clients never send one)
    require_currency: bool = False
    # gateway: a bad config rollout sends order lookups to a path orders doesn't serve
    orders_lookup_prefix: str = ""
    # orders: release 3.10.0 runs an extra slow "related orders" query on every lookup
    lookup_slow_ms: int = Field(default=0, ge=0)
    # orders: a bad config rollout overrides the timeout to payments (0 = use the setting)
    payments_timeout_ms: int = Field(default=0, ge=0)
    # payments: release 1.3.3 sends the wrong API key, so the provider rejects every charge
    provider_auth_error: bool = False
    # payments: release 1.5.0 scores each charge for fraud with CPU-bound code on the event loop
    fraud_check_ms: int = Field(default=0, ge=0)
    # orders: release 3.11.0 sends amounts to payments in cents but payments expects units
    amount_in_cents: bool = False
    # orders: release 3.12.0 calls payments twice per order (a refactor left the old call in)
    duplicate_charge_calls: bool = False
    # orders: publishing order events to analytics fails; logged as errors, orders still succeed
    analytics_errors: bool = False
    # payments: release 1.6.1 opens a new provider connection per charge (TLS handshake each time)
    provider_connect_ms: int = Field(default=0, ge=0)


class ChaosUpdate(BaseModel):
    provider_latency_ms: int | None = Field(default=None, ge=0)
    provider_error_rate: float | None = Field(default=None, ge=0, le=1)
    strict_currency: bool | None = None
    deprecation_warnings: bool | None = None
    slow_query_ms: int | None = Field(default=None, ge=0)
    leak_kb_per_order: int | None = Field(default=None, ge=0)
    orders_timeout_ms: int | None = Field(default=None, ge=0)
    require_currency: bool | None = None
    orders_lookup_prefix: str | None = None
    lookup_slow_ms: int | None = Field(default=None, ge=0)
    payments_timeout_ms: int | None = Field(default=None, ge=0)
    provider_auth_error: bool | None = None
    fraud_check_ms: int | None = Field(default=None, ge=0)
    amount_in_cents: bool | None = None
    duplicate_charge_calls: bool | None = None
    analytics_errors: bool | None = None
    provider_connect_ms: int | None = Field(default=None, ge=0)


class ReleaseUpdate(BaseModel):
    version: str


class Chaos:
    def __init__(self) -> None:
        self.state = ChaosState()
        self._reset_hooks: list[Callable[[], None]] = []

    def update(self, change: ChaosUpdate) -> ChaosState:
        self.state = self.state.model_copy(update=change.model_dump(exclude_none=True))
        return self.state

    def on_reset(self, hook: Callable[[], None]) -> None:
        """Registers cleanup for side effects a fault leaves behind (like leaked memory)."""
        self._reset_hooks.append(hook)

    def reset(self) -> None:
        self.state = ChaosState()
        for hook in self._reset_hooks:
            hook()


chaos = Chaos()

# Fault injection control plane. The request middleware skips /admin so these calls
# never show up in logs or metrics: agents must not be able to see that a fault was injected.
# Deliberately unauthenticated: the sandbox only runs locally. A real control plane like
# this would sit on an internal network behind auth (see D22).
router = APIRouter(prefix="/admin", include_in_schema=False)


@router.get("/chaos")
async def get_chaos() -> ChaosState:
    return chaos.state


@router.put("/chaos")
async def put_chaos(change: ChaosUpdate) -> ChaosState:
    return chaos.update(change)


@router.put("/release")
async def put_release(change: ReleaseUpdate) -> dict[str, str]:
    release.deploy(change.version)
    return {"version": release.version}


@router.post("/reset")
async def reset() -> dict[str, str]:
    chaos.reset()
    release.reset()
    return {"status": "reset", "version": release.version}
