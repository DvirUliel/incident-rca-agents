"""Runs one investigation end to end. Shared by the CLI, the eval runner and the API."""

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any

import httpx
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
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
from investigator.tracing import flush_traces, trace_config

# Called with LangGraph's stream mode ("custom" or "updates") and the chunk, as they happen.
# Async so the API can save each event before the run continues.
OnEvent = Callable[[str, Any], Awaitable[None]]


async def _ignore(mode: str, chunk: Any) -> None:
    pass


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


class IncompleteInvestigationError(RuntimeError):
    """The graph stopped without writing a report."""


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
    on_event: OnEvent = _ignore,
    *,
    thread_id: str | None = None,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    build: Callable[[httpx.AsyncClient], Deps] | None = None,
) -> InvestigationResult:
    """Start the investigation, or continue it from its last checkpoint if it has one.

    With a persistent checkpointer and the same thread_id, calling this again after a crash
    resumes where the run stopped: finished steps (and finished parallel workers) don't run
    again. `build` replaces the real models and tools, for tests.
    """
    thread_id = thread_id or str(uuid.uuid4())
    config: RunnableConfig = {
        **trace_config(settings, thread_id),
        "configurable": {"thread_id": thread_id},
    }
    async with httpx.AsyncClient(timeout=10) as client:
        deps = build(client) if build else build_deps(settings, client)
        graph = build_graph(deps, checkpointer or InMemorySaver())
        saved = await graph.aget_state(config)
        if not saved.values:
            graph_input: dict[str, Any] | None = {
                "alert": alert,
                "fired_at": fired_at,
                "started_at": datetime.now(UTC),
            }
        elif saved.next:
            graph_input = None  # None means "continue from the checkpoint".
        else:
            return _result(saved.values)  # It finished before a crash.

        # "sync": each step is saved before the next one starts, so a crash loses no
        # finished step (a few ms per step, about 5 steps per run).
        try:
            async for mode, chunk in graph.astream(
                graph_input, config, stream_mode=["custom", "updates"], durability="sync"
            ):
                await on_event(mode, chunk)
        finally:
            await flush_traces(settings)
        return _result((await graph.aget_state(config)).values)


def _result(state: dict[str, Any]) -> InvestigationResult:
    if state.get("report") is None:
        raise IncompleteInvestigationError("the investigation ended without a report")
    usage: list[LLMCall] = state.get("usage", [])
    started_at: datetime = state["started_at"]
    return InvestigationResult(
        alert=state["alert"],
        fired_at=state["fired_at"],
        started_at=started_at,
        report=state["report"],
        hypotheses=state.get("hypotheses", []),
        findings=state.get("findings", []),
        evidence_checks=state.get("evidence_checks", []),
        verdict=state.get("verdict"),
        judge_rounds=state.get("judge_rounds", 0),
        usage=usage,
        cost_usd=cost_usd(usage),
        # Wall-clock time since the start, so a resumed run includes the time it was down.
        duration_s=round((datetime.now(UTC) - started_at).total_seconds(), 1),
    )
