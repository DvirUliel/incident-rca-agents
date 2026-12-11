"""Inject and reset faults. Used by the chaos CLI and by the eval runner."""

import os
import subprocess
import time
from collections.abc import Callable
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
STOPPABLE = ("postgres", "orders", "payments")
# Background database jobs run under this name, so reset can find and end them.
DB_JOB_NAME = "nightly-report"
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
    for deploy in scenario.deploys:
        record = record_deploy(deploy)
        done.append(f"deploy recorded: {record['id']} {record['service']} {record['version']}")
    for container in scenario.stop:
        _compose("stop", container)
        done.append(f"stopped {container}")
    if scenario.db_job:
        _psql(scenario.db_job, detach=True)
        done.append(f"started database job {DB_JOB_NAME}")
    return done


def reset() -> list[str]:
    """Back to healthy: flags and releases reset, containers started, deploy log rebuilt."""
    done = []
    # Containers first: a stopped service can't take its reset call.
    _compose("start", *STOPPABLE)
    _psql(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        f"WHERE application_name = '{DB_JOB_NAME}'"
    )
    _wait_until_up()
    # Flags before readiness: a fault still running (like a slow query) keeps orders from ready.
    with httpx.Client(timeout=5) as client:
        for service, url in SERVICE_URLS.items():
            client.post(f"{url}/admin/reset").raise_for_status()
            done.append(f"{service} reset")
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


def _psql(sql: str, *, detach: bool = False) -> None:
    """Runs SQL on the orders database as the admin user, inside the Postgres container."""
    _compose(
        "exec",
        *(["-d"] if detach else []),
        "-T",
        "-e",
        f"PGAPPNAME={DB_JOB_NAME}" if detach else "PGAPPNAME=chaos",
        "postgres",
        "psql",
        "-U",
        "rca",
        "-d",
        "orders",
        "-c",
        sql,
    )


def _wait_until_up() -> None:
    """Started containers take a few seconds before they answer."""
    _wait_for(
        lambda client: all(
            client.get(f"{url}/healthz").status_code == 200 for url in SERVICE_URLS.values()
        ),
        "services not up",
    )


def _wait_until_ready() -> None:
    """Orders' readiness check runs a query, so it passes only once the database is back."""
    _wait_for(
        lambda client: client.get(f"{SERVICE_URLS['orders']}/readyz").status_code == 200,
        "orders not ready",
    )


def _wait_for(check: Callable[[httpx.Client], bool], failure: str) -> None:
    deadline = time.monotonic() + READY_TIMEOUT_S
    with httpx.Client(timeout=5) as client:
        while True:
            try:
                if check(client):
                    return
            except httpx.HTTPError:
                pass
            if time.monotonic() > deadline:
                raise TimeoutError(f"{failure} after {READY_TIMEOUT_S}s")
            time.sleep(1)
