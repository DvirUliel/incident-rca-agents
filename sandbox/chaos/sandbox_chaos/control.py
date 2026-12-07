"""Inject and reset faults. Used by the chaos CLI and by the eval runner."""

import os
import subprocess
import time
from pathlib import Path

import httpx

from sandbox_chaos.deploys import record_deploy, reset_log
from sandbox_chaos.scenarios import SCENARIOS

SERVICE_URLS = {
    "gateway": os.environ.get("GATEWAY_ADMIN_URL", "http://localhost:8081"),
    "orders": os.environ.get("ORDERS_ADMIN_URL", "http://localhost:8082"),
    "payments": os.environ.get("PAYMENTS_ADMIN_URL", "http://localhost:8083"),
}
# Containers a scenario may stop; reset always starts them again.
STOPPABLE = ("postgres",)
REPO_ROOT = Path(__file__).resolve().parents[3]
READY_TIMEOUT_S = 60


class UnknownScenarioError(ValueError):
    pass


def inject(name: str) -> list[str]:
    """Applies a scenario and returns a line per action, for the caller to print."""
    scenario = SCENARIOS.get(name)
    if scenario is None:
        raise UnknownScenarioError(name)
    done = []
    with httpx.Client(timeout=5) as client:
        for call in scenario.calls:
            client.put(
                f"{SERVICE_URLS[call.service]}{call.path}", json=call.body
            ).raise_for_status()
            done.append(f"{call.service}{call.path} <- {call.body}")
    if scenario.deploy:
        record = record_deploy(scenario.deploy)
        done.append(f"deploy recorded: {record['id']} {record['service']} {record['version']}")
    for container in scenario.stop:
        _compose("stop", container)
        done.append(f"stopped {container}")
    return done


def reset() -> list[str]:
    """Back to healthy: flags and releases reset, containers started, deploy log rebuilt."""
    done = []
    # Flags first: a fault still running (like a slow query) would keep orders from ready.
    with httpx.Client(timeout=5) as client:
        for service, url in SERVICE_URLS.items():
            client.post(f"{url}/admin/reset").raise_for_status()
            done.append(f"{service} reset")
    _compose("start", *STOPPABLE)
    _wait_until_ready()
    done.append("all containers running, orders ready")
    reset_log()
    done.append("deploy log rebuilt from seed")
    return done


def status() -> dict[str, dict[str, object]]:
    with httpx.Client(timeout=5) as client:
        return {
            service: {k: v for k, v in client.get(f"{url}/admin/chaos").json().items() if v}
            for service, url in SERVICE_URLS.items()
        }


def _compose(command: str, *services: str) -> None:
    subprocess.run(
        ["docker", "compose", command, *services],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
    )


def _wait_until_ready() -> None:
    """Orders' readiness check runs a query, so it passes only once the database is back."""
    deadline = time.monotonic() + READY_TIMEOUT_S
    with httpx.Client(timeout=5) as client:
        while True:
            try:
                if client.get(f"{SERVICE_URLS['orders']}/readyz").status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            if time.monotonic() > deadline:
                raise TimeoutError(f"orders not ready after {READY_TIMEOUT_S}s")
            time.sleep(1)
