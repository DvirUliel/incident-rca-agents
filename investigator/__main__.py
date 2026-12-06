"""CLI: uv run python -m investigator "High 5xx rate on gateway /checkout" """

import argparse
import asyncio
import json
import logging
import sys
import time
from datetime import UTC, datetime
from functools import partial
from typing import Any

import httpx

from investigator.config import Settings, get_settings
from investigator.graph.build import build_graph
from investigator.graph.deps import Deps
from investigator.graph.llm import MissingApiKeyError, chat_model
from investigator.graph.state import Finding, Hypothesis, LLMCall, RCAReport
from investigator.graph.toolbox import build_toolbox
from investigator.graph.workers import ToolCallEvent
from investigator.pricing import cost_usd
from investigator.tools.topology import get_topology


async def investigate(alert: str, settings: Settings, as_json: bool) -> None:
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=10) as client:
        deps = Deps(
            settings=settings,
            planner_model=chat_model(settings, settings.planner_model, settings.planner_effort),
            worker_model=chat_model(settings, settings.worker_model, settings.worker_effort),
            reporter_model=chat_model(settings, settings.reporter_model, settings.reporter_effort),
            toolbox=partial(build_toolbox, settings, client),
            topology=get_topology(settings.topology_path),
        )
        graph = build_graph(deps)
        final: dict[str, Any] = {}
        say = (lambda _: None) if as_json else print
        say(f"Investigating: {alert}\n")
        async for mode, chunk in graph.astream(
            {"alert": alert, "started_at": datetime.now(UTC)},
            stream_mode=["custom", "updates", "values"],
        ):
            if mode == "custom" and isinstance(chunk, ToolCallEvent):
                say(
                    f"  [{chunk.worker}] {chunk.tool} {json.dumps(chunk.args)}"
                    f"{'' if chunk.ok else '  -> error'}"
                )
            elif mode == "updates" and isinstance(chunk, dict):
                for node, update in chunk.items():
                    say(_describe(node, update or {}))
            elif mode == "values" and isinstance(chunk, dict):
                final = chunk

    report: RCAReport = final["report"]
    usage: list[LLMCall] = final.get("usage", [])
    if as_json:
        print(
            json.dumps(
                {
                    "report": report.model_dump(mode="json"),
                    "findings": [f.model_dump(mode="json") for f in final["findings"]],
                    "cost_usd": cost_usd(usage),
                },
                indent=2,
            )
        )
        return
    print(_format_report(report))
    print(_format_cost(usage, time.monotonic() - started))


def _describe(node: str, update: dict[str, Any]) -> str:
    if node == "planner":
        hypotheses: list[Hypothesis] = update.get("hypotheses", [])
        lines = [f"{i}. {h.service}: {h.description}" for i, h in enumerate(hypotheses, 1)]
        return "[planner] hypotheses:\n  " + "\n  ".join(lines) + "\n"
    if node == "worker":
        finding: Finding = update["findings"][0]
        if finding.status == "failed":
            return f"[{finding.worker}] FAILED: {finding.error}\n"
        return f"[{finding.worker}] finding ({finding.confidence:.2f}): {finding.claim}\n"
    return f"[{node}] done\n"


def _format_report(report: RCAReport) -> str:
    lines = [
        "=" * 70,
        f"ROOT CAUSE: {report.root_cause_service} ({report.category}), "
        f"confidence {report.confidence:.2f}",
        "=" * 70,
        report.summary,
        "",
        "Timeline:",
        *[f"  {e.time}  {e.event}" for e in report.timeline],
        "",
        "Evidence:",
        *[f"  [{e.tool}] {e.query}\n      {e.snippet}" for e in report.evidence],
        "",
        f"Suggested fix: {report.suggested_fix}",
    ]
    return "\n".join(lines)


def _format_cost(usage: list[LLMCall], seconds: float) -> str:
    tokens_in = sum(c.input_tokens for c in usage)
    tokens_out = sum(c.output_tokens for c in usage)
    cost = cost_usd(usage)
    price = f"${cost:.4f}" if cost is not None else "unknown price"
    return (
        f"\n{len(usage)} LLM calls, {tokens_in:,} input / {tokens_out:,} output tokens, "
        f"{price}, {seconds:.1f}s"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Investigate an alert in the sandbox.")
    parser.add_argument("alert", help='e.g. "High 5xx rate on gateway /checkout"')
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args()

    settings = get_settings()
    logging.basicConfig(level=settings.log_level, stream=sys.stderr)
    # One line per HTTP request is noise (httpx2 is what the Anthropic SDK uses).
    for noisy in ("httpx", "httpx2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        asyncio.run(investigate(args.alert, settings, args.json))
    except MissingApiKeyError as exc:
        sys.exit(f"error: {exc}")


if __name__ == "__main__":
    main()
