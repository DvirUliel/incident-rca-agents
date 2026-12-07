"""Inject and reset faults in the running sandbox.

uv run chaos list
uv run chaos inject bad-deploy-payments
uv run chaos status
uv run chaos reset
"""

import argparse
import json
import subprocess
import sys

import httpx

from sandbox_chaos import control
from sandbox_chaos.scenarios import SCENARIOS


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
            for scenario in SCENARIOS.values():
                print(f"{scenario.name:<36} {scenario.description}")
        elif args.command == "inject":
            _print_lines(control.inject(args.scenario))
            print(f"injected {args.scenario}")
        elif args.command == "reset":
            _print_lines(control.reset())
            print("sandbox reset")
        elif args.command == "status":
            for service, active in control.status().items():
                print(f"  {service:<9} {json.dumps(active) if active else 'healthy'}")
    except control.UnknownScenarioError:
        sys.exit(f"unknown scenario {args.scenario!r}. Try: chaos list")
    except httpx.ConnectError:
        sys.exit("can't reach the sandbox. Is it running? (docker compose up -d)")
    except subprocess.CalledProcessError as exc:
        sys.exit(f"docker compose failed: {exc.stderr.decode().strip()}")


def _print_lines(lines: list[str]) -> None:
    for line in lines:
        print(f"  {line}")
