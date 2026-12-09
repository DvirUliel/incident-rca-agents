"""The lab API: lets the demo UI list scenarios, inject one and reset the sandbox.

It's a separate app next to the sandbox, never part of the investigator, so the investigator
can't reach fault injection or the answers (D39). It can stop containers, so it listens on
localhost only. Ground truth is never sent: the UI gets the fault's description and the alert.

Run: uv run uvicorn evals.lab:create_lab --factory --port 8090
"""

import json
import logging
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Protocol

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, JsonValue
from sandbox_chaos import control
from sandbox_chaos.scenarios import SCENARIOS

from evals.scenario import EvalScenario, load_scenarios

logger = logging.getLogger("evals.lab")


class Chaos(Protocol):
    """What the lab needs from the chaos tooling. The `control` module itself fits."""

    def inject(self, name: str) -> list[str]: ...
    def reset(self) -> list[str]: ...
    def status(self) -> dict[str, dict[str, object]]: ...


class LabScenario(BaseModel):
    name: str
    fault: str
    alert: str
    warmup_seconds: int


class ServiceFaults(BaseModel):
    service: str
    # The chaos flags that are switched on, e.g. {"provider_latency_ms": 2500}.
    flags: dict[str, JsonValue]


class LabStatus(BaseModel):
    # What this lab injected. Faults injected from the CLI show up in `services` only.
    injected: str | None
    injected_at: datetime | None
    services: list[ServiceFaults]


class InjectRequest(BaseModel):
    scenario: str


class Lab:
    """Remembers the injected scenario and allows one inject or reset at a time."""

    def __init__(self, chaos: Chaos, scenarios: list[EvalScenario]) -> None:
        self.chaos = chaos
        self.scenarios = {s.name: s for s in scenarios}
        self.injected: str | None = None
        self.injected_at: datetime | None = None
        self._busy = threading.Lock()

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        # A reset can take a minute (it waits for Postgres); a second click shouldn't overlap.
        if not self._busy.acquire(blocking=False):
            raise HTTPException(409, "the sandbox is busy with another inject or reset")
        try:
            yield
        finally:
            self._busy.release()

    def status(self) -> LabStatus:
        return LabStatus(
            injected=self.injected,
            injected_at=self.injected_at,
            services=[
                ServiceFaults.model_validate({"service": service, "flags": flags})
                for service, flags in self.chaos.status().items()
            ],
        )

    def inject(self, name: str) -> LabStatus:
        scenario = self.scenarios.get(name)
        if scenario is None:
            raise HTTPException(404, f"unknown scenario {name!r}")
        with self.exclusive():
            if self.injected:
                raise HTTPException(409, f"{self.injected} is still injected; reset first")
            self.chaos.inject(scenario.fault)
            self.injected, self.injected_at = name, datetime.now(UTC)
        return self.status()

    def reset(self) -> LabStatus:
        with self.exclusive():
            self.chaos.reset()
            self.injected, self.injected_at = None, None
        return self.status()


def create_lab(chaos: Chaos = control, scenarios: list[EvalScenario] | None = None) -> FastAPI:
    lab = Lab(chaos, load_scenarios() if scenarios is None else scenarios)
    app = FastAPI(title="Incident RCA lab", version="0.1.0")

    # Plain `def` endpoints: FastAPI runs them in a thread pool, since chaos calls block.
    @app.get("/scenarios")
    def list_scenarios() -> list[LabScenario]:
        return [
            LabScenario(
                name=s.name,
                fault=SCENARIOS[s.fault].description,
                alert=s.alert,
                warmup_seconds=s.warmup_seconds,
            )
            for s in lab.scenarios.values()
        ]

    @app.get("/status")
    def get_status() -> LabStatus:
        return lab.status()

    @app.post("/inject")
    def inject(body: InjectRequest) -> LabStatus:
        return lab.inject(body.scenario)

    @app.post("/reset")
    def reset() -> LabStatus:
        return lab.reset()

    @app.exception_handler(httpx.HTTPError)
    async def sandbox_unreachable(request: Request, exc: httpx.HTTPError) -> JSONResponse:
        return JSONResponse({"detail": "the sandbox isn't reachable; is it running?"}, 503)

    @app.exception_handler(subprocess.CalledProcessError)
    async def compose_failed(request: Request, exc: subprocess.CalledProcessError) -> JSONResponse:
        logger.error("docker compose failed", extra={"stderr": exc.stderr})
        return JSONResponse({"detail": "docker compose failed; see the lab's log"}, 500)

    return app


if __name__ == "__main__":
    print(json.dumps(create_lab(scenarios=[]).openapi(), indent=2, sort_keys=True))
