"""The whole graph with fakes: fan-out to 3 workers, merging, partial failure, streaming."""

from datetime import UTC, datetime
from typing import Any

import httpx
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from pydantic import BaseModel

from investigator.graph.build import build_graph
from investigator.graph.deps import Deps
from investigator.graph.state import (
    WORKER_KINDS,
    Hypothesis,
    PlannerOutput,
    RCAReport,
    WorkerKind,
)
from investigator.graph.toolbox import AgentTool, Toolbox
from investigator.graph.workers import ToolCallEvent
from investigator.tools.topology import Topology
from tests.investigator.graph.fakes import ScriptedChatModel, make_settings, reply, submit

STARTED_AT = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
PLAN = PlannerOutput(
    hypotheses=[Hypothesis(service="payments", description="bad deploy")],
    logs_task="TASK:logs",
    metrics_task="TASK:metrics",
    deploy_task="TASK:deploy",
)
REPORT = RCAReport(
    root_cause_service="payments",
    category="code_change",
    summary="payments 1.4.0 crashes on charges without a currency",
    timeline=[],
    evidence=[],
    confidence=0.9,
    suggested_fix="roll back payments to 1.3.2",
)


class Args(BaseModel):
    q: str


class Result(BaseModel):
    rows: int


def worker_script(messages: list[BaseMessage]) -> AIMessage:
    """Each worker calls its tool once, then submits. The task text tells us which worker."""
    kind = str(messages[1].content).split("TASK:")[1]
    if any(isinstance(m, ToolMessage) for m in messages):
        return submit(claim=f"{kind} claim")
    return reply((f"{kind}_tool", {"q": "x"}))


def toolbox(broken: WorkerKind | None = None) -> Toolbox:
    def tool(kind: WorkerKind) -> AgentTool:
        async def run(args: Args) -> BaseModel:
            if kind == broken:
                raise httpx.ConnectError("backend down")
            return Result(rows=1)

        return AgentTool(f"{kind}_tool", "fake", Args, run)

    return {kind: [tool(kind)] for kind in WORKER_KINDS}


def deps(broken: WorkerKind | None = None) -> Deps:
    return Deps(
        settings=make_settings(),
        planner_model=ScriptedChatModel(structured_outputs={"PlannerOutput": PLAN}),
        worker_model=ScriptedChatModel(script=worker_script),
        reporter_model=ScriptedChatModel(structured_outputs={"RCAReport": REPORT}),
        toolbox=lambda now: toolbox(broken),
        topology=Topology(services=[]),
    )


async def run(graph_deps: Deps) -> dict[str, Any]:
    graph = build_graph(graph_deps)
    return await graph.ainvoke({"alert": "5xx on gateway", "started_at": STARTED_AT})


async def test_planner_fans_out_to_three_workers_then_reports() -> None:
    state = await run(deps())

    assert sorted(f.worker for f in state["findings"]) == ["deploy", "logs", "metrics"]
    assert all(f.status == "ok" for f in state["findings"])
    assert state["report"] == REPORT
    # planner + 2 turns per worker + reporter, merged from parallel branches by the reducer
    assert [c.node for c in state["usage"]].count("planner") == 1
    assert len(state["usage"]) == 1 + 3 * 2 + 1


async def test_one_failed_worker_does_not_stop_the_investigation() -> None:
    state = await run(deps(broken="deploy"))

    by_worker = {f.worker: f for f in state["findings"]}
    assert by_worker["deploy"].status == "failed"
    assert by_worker["logs"].status == "ok"
    assert state["report"] == REPORT


async def test_no_findings_means_no_reporter_call() -> None:
    graph_deps = deps()
    failing = ScriptedChatModel(script=lambda _: reply(text="no idea"))
    graph_deps = Deps(**{**graph_deps.__dict__, "worker_model": failing})

    state = await run(graph_deps)

    assert state["report"].category == "unknown"
    assert "reporter" not in [c.node for c in state["usage"]]


async def test_tool_calls_are_streamed_as_events() -> None:
    graph = build_graph(deps())

    events = [
        chunk
        async for chunk in graph.astream(
            {"alert": "5xx", "started_at": STARTED_AT}, stream_mode="custom"
        )
    ]

    assert sorted(e.worker for e in events if isinstance(e, ToolCallEvent)) == [
        "deploy",
        "logs",
        "metrics",
    ]
