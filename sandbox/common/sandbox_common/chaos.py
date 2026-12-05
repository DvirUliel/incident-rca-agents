from fastapi import APIRouter
from pydantic import BaseModel, Field

from sandbox_common.release import release


class ChaosState(BaseModel):
    # payments: extra delay from the (simulated) external payment provider
    provider_latency_ms: int = Field(default=0, ge=0)
    # payments: behaviour of the buggy 1.4.0 release (currency becomes required)
    strict_currency: bool = False
    # orders: the per-order history query becomes slow and holds its DB connection
    slow_query_ms: int = Field(default=0, ge=0)


class ChaosUpdate(BaseModel):
    provider_latency_ms: int | None = Field(default=None, ge=0)
    strict_currency: bool | None = None
    slow_query_ms: int | None = Field(default=None, ge=0)


class ReleaseUpdate(BaseModel):
    version: str


class Chaos:
    def __init__(self) -> None:
        self.state = ChaosState()

    def update(self, change: ChaosUpdate) -> ChaosState:
        self.state = self.state.model_copy(update=change.model_dump(exclude_none=True))
        return self.state

    def reset(self) -> None:
        self.state = ChaosState()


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
