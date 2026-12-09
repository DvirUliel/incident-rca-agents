"""CLI: uv run python -m investigator "High 5xx rate on gateway /checkout" """

import argparse
import asyncio
import json
import logging
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

from investigator.config import get_settings
from investigator.graph.llm import MissingApiKeyError
from investigator.graph.state import EvidenceCheck, Finding, Hypothesis, JudgeReview, RCAReport
from investigator.graph.workers import ToolCallEvent
from investigator.run import InvestigationResult, investigate


async def print_event(mode: str, chunk: Any) -> None:
    if mode == "custom" and isinstance(chunk, ToolCallEvent):
        error = "" if chunk.ok else "  -> error"
        print(f"  [{chunk.worker}] {chunk.tool} {json.dumps(chunk.args)}{error}")
    elif mode == "updates" and isinstance(chunk, dict):
        for node, update in chunk.items():
            print(_describe(node, update or {}))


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
    if node == "judge":
        return _describe_judge(update["verdict"], update.get("evidence_checks", []))
    return f"[{node}] done\n"


def _describe_judge(verdict: JudgeReview, checks: list[EvidenceCheck]) -> str:
    verified = sum(c.verified for c in checks)
    lines = [f"[judge] evidence verified: {verified}/{len(checks)}"]
    lines += [
        f"  rejected [{c.worker}] {c.evidence.snippet[:80]!r}: {c.reason}"
        for c in checks
        if not c.verified
    ]
    lines.append(f"[judge] {verdict.decision}: {verdict.assessment}")
    lines += [f"  follow-up for {t.worker}: {t.objective}" for t in verdict.follow_ups]
    return "\n".join(lines) + "\n"


def format_report(report: RCAReport) -> str:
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


def format_cost(result: InvestigationResult) -> str:
    tokens_in = sum(c.input_tokens for c in result.usage)
    tokens_out = sum(c.output_tokens for c in result.usage)
    price = f"${result.cost_usd:.4f}" if result.cost_usd is not None else "unknown price"
    return (
        f"\n{len(result.usage)} LLM calls, {tokens_in:,} input / {tokens_out:,} output tokens, "
        f"{price}, {result.duration_s:.1f}s"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Investigate an alert in the sandbox.")
    parser.add_argument("alert", help='e.g. "High 5xx rate on gateway /checkout"')
    parser.add_argument(
        "--firing-for",
        type=float,
        default=2,
        metavar="MINUTES",
        help="how long the alert has been firing (default 2)",
    )
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args()
    fired_at = datetime.now(UTC) - timedelta(minutes=args.firing_for)

    settings = get_settings()
    logging.basicConfig(level=settings.log_level, stream=sys.stderr)
    # One line per HTTP request is noise (httpx2 is what the Anthropic SDK uses).
    for noisy in ("httpx", "httpx2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        if args.json:
            result = asyncio.run(investigate(args.alert, fired_at, settings))
            print(result.model_dump_json(indent=2))
            return
        print(f"Investigating: {args.alert}\n")
        result = asyncio.run(investigate(args.alert, fired_at, settings, print_event))
    except MissingApiKeyError as exc:
        sys.exit(f"error: {exc}")
    print(format_report(result.report))
    print(format_cost(result))


if __name__ == "__main__":
    main()
