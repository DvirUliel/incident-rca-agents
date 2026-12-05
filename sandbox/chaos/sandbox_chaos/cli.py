"""Inject and reset faults in the running sandbox.

uv run chaos list
uv run chaos inject bad-deploy-payments
uv run chaos status
uv run chaos reset
"""

import argparse
import json
import os
import sys

import httpx

from sandbox_chaos.deploys import record_deploy, reset_log
from sandbox_chaos.scenarios import SCENARIOS

SERVICE_URLS = {
    "gateway": os.environ.get("GATEWAY_ADMIN_URL", "http://localhost:8081"),
    "orders": os.environ.get("ORDERS_ADMIN_URL", "http://localhost:8082"),
    "payments": os.environ.get("PAYMENTS_ADMIN_URL", "http://localhost:8083"),
}


def cmd_list() -> None:
    for scenario in SCENARIOS.values():
        print(f"{scenario.name:<24} {scenario.description}")


def cmd_inject(name: str) -> None:
    scenario = SCENARIOS.get(name)
    if scenario is None:
        sys.exit(f"unknown scenario {name!r}. Try: chaos list")
    with httpx.Client(timeout=5) as client:
        for call in scenario.calls:
            client.put(
                f"{SERVICE_URLS[call.service]}{call.path}", json=call.body
            ).raise_for_status()
            print(f"  {call.service}{call.path} <- {call.body}")
    if scenario.deploy:
        record = record_deploy(scenario.deploy)
        print(f"  deploy recorded: {record['id']} {record['service']} {record['version']}")
    print(f"injected {name}")


def cmd_reset() -> None:
    with httpx.Client(timeout=5) as client:
        for service, url in SERVICE_URLS.items():
            client.post(f"{url}/admin/reset").raise_for_status()
            print(f"  {service} reset")
    reset_log()
    print("sandbox reset, deploy log rebuilt from seed")


def cmd_status() -> None:
    with httpx.Client(timeout=5) as client:
        for service, url in SERVICE_URLS.items():
            state = client.get(f"{url}/admin/chaos").json()
            active = {k: v for k, v in state.items() if v}
            print(f"  {service:<9} {json.dumps(active) if active else 'healthy'}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="chaos", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    sub.add_parser("status")
    sub.add_parser("reset")
    inject = sub.add_parser("inject")
    inject.add_argument("scenario")
    args = parser.parse_args()

    try:
        if args.command == "list":
            cmd_list()
        elif args.command == "inject":
            cmd_inject(args.scenario)
        elif args.command == "reset":
            cmd_reset()
        elif args.command == "status":
            cmd_status()
    except httpx.ConnectError:
        sys.exit("can't reach the sandbox. Is it running? (docker compose up -d)")
