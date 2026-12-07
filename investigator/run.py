"""Runs one investigation end to end. Shared by the CLI and the eval runner."""

import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any

import httpx
from pydantic import BaseModel

from investigator.config import Settings
from investigator.graph.build import build_graph
from investigator.graph.deps import Deps
from investigator.graph.llm import chat_model
from investigator.graph.state import (
    EvidenceCheck,
    Finding,
    Hypothesis,
    JudgeReview,
    LLMCall,
    RCAReport,
)
from investigator.graph.toolbox import build_toolbox
from investigator.pricing import cost_usd
from investigator.tools.topology import get_topology

# Called with LangGraph's stream mode ("custom" or "updates") and the chunk, as they happen.
OnEvent = Callable[[str, Any], None]


class InvestigationResult(BaseModel):
    alert: str
    fired_at: datetime
    started_at: datetime
    report: RCAReport
    hypotheses: list[Hypothesis]
    findings: list[Finding]
    evidence_checks: list[EvidenceCheck]
    verdict: JudgeReview | None
    judge_rounds: int
    usage: list[LLMCall]
    cost_usd: float | None
    duration_s: float


def build_deps(settings: Settings, client: httpx.AsyncClient) -> Deps:
    return Deps(
        settings=settings,
        planner_model=chat_model(settings, settings.planner_model, settings.planner_effort),
        worker_model=chat_model(settings, settings.worker_model, settings.worker_effort),
        judge_model=chat_model(settings, settings.judge_model, settings.judge_effort),
        reporter_model=chat_model(settings, settings.reporter_model, settings.reporter_effort),
        toolbox=partial(build_toolbox, settings, client),
        topology=get_topology(settings.topology_path),
    )


async def investigate(
    alert: str,
    fired_at: datetime,
    settings: Settings,
    on_event: OnEvent = lambda mode, chunk: None,
) -> InvestigationResult:
    started = time.monotonic()
    started_at = datetime.now(UTC)
    final: dict[str, Any] = {}
    async with httpx.AsyncClient(timeout=10) as client:
        graph = build_graph(build_deps(settings, client))
        async for mode, chunk in graph.astream(
            {"alert": alert, "fired_at": fired_at, "started_at": started_at},
            stream_mode=["custom", "updates", "values"],
        ):
            if mode == "values" and isinstance(chunk, dict):
                final = chunk
            else:
                on_event(mode, chunk)

    usage: list[LLMCall] = final.get("usage", [])
    return InvestigationResult(
        alert=alert,
        fired_at=fired_at,
        started_at=started_at,
        report=final["report"],
        hypotheses=final.get("hypotheses", []),
        findings=final.get("findings", []),
        evidence_checks=final.get("evidence_checks", []),
        verdict=final.get("verdict"),
        judge_rounds=final.get("judge_rounds", 0),
        usage=usage,
        cost_usd=cost_usd(usage),
        duration_s=round(time.monotonic() - started, 1),
    )
