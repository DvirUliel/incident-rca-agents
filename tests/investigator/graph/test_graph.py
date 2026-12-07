"""The whole graph with fakes: fan-out, merging, the Judge loop and its cap, partial failure."""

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
    JudgeReview,
    PlannerOutput,
    RCAReport,
    Task,
    WorkerKind,
)
from investigator.graph.toolbox import AgentTool, Toolbox
from investigator.graph.workers import ToolCallEvent
from investigator.tools.topology import Topology
from tests.investigator.graph.fakes import ScriptedChatModel, make_settings, reply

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
ACCEPT = JudgeReview(decision="accept", assessment="payments deploy is the cause")
MORE_LOGS = JudgeReview(
    decision="needs_more",
    assessment="timing unclear",
    follow_ups=[Task(worker="logs", objective="TASK:logs")],
)


class Args(BaseModel):
    q: str


class Result(BaseModel):
    rows: int


def worker_script(messages: list[BaseMessage]) -> AIMessage:
    """Each worker calls its tool once, then submits. The task text tells us which worker."""
    kind = str(messages[1].content).split("TASK:")[1]
    if any(isinstance(m, ToolMessage) for m in messages):
        evidence = [{"tool": f"{kind}_tool", "query": "x", "snippet": "1"}]
        return reply(
            ("submit_finding", {"claim": f"{kind} claim", "confidence": 0.8, "evidence": evidence})
        )
    return reply((f"{kind}_tool", {"q": "x"}))


def toolbox(broken: WorkerKind | None = None) -> Toolbox:
    def tool(kind: WorkerKind) -> AgentTool:
        async def run(args: Args) -> BaseModel:
            if kind == broken:
                raise httpx.ConnectError("backend down")
            return Result(rows=1)

        return AgentTool(f"{kind}_tool", "fake", Args, run, query_arg="q")

    return {kind: [tool(kind)] for kind in WORKER_KINDS}


def deps(
    broken: WorkerKind | None = None, reviews: list[JudgeReview] | None = None, **settings: Any
) -> Deps:
    return Deps(
        settings=make_settings(**settings),
        planner_model=ScriptedChatModel(structured_outputs={"PlannerOutput": PLAN}),
        worker_model=ScriptedChatModel(script=worker_script),
        judge_model=ScriptedChatModel(
            structured_outputs={"JudgeReview": list(reviews or [ACCEPT])}
        ),
        reporter_model=ScriptedChatModel(structured_outputs={"RCAReport": REPORT}),
        toolbox=lambda now, fired_at: toolbox(broken),
        topology=Topology(services=[]),
    )


async def run(graph_deps: Deps) -> dict[str, Any]:
    graph = build_graph(graph_deps)
    return await graph.ainvoke(
        {"alert": "5xx on gateway", "fired_at": STARTED_AT, "started_at": STARTED_AT}
    )


def nodes(state: dict[str, Any]) -> list[str]:
    return [c.node for c in state["usage"]]


async def test_planner_fans_out_to_three_workers_judge_accepts_then_reports() -> None:
    state = await run(deps())

    assert sorted(f.worker for f in state["findings"]) == ["deploy", "logs", "metrics"]
    assert all(f.status == "ok" for f in state["findings"])
    assert state["report"] == REPORT
    assert state["judge_rounds"] == 1
    # planner + 2 turns per worker + judge + reporter, merged by the reducer
    assert len(state["usage"]) == 1 + 3 * 2 + 1 + 1


async def test_judge_verifies_evidence_by_rerunning_the_cited_query() -> None:
    state = await run(deps())

    checks = state["evidence_checks"]
    assert sorted(c.worker for c in checks) == ["deploy", "logs", "metrics"]
    assert all(c.verified for c in checks)


async def test_follow_up_runs_only_the_requested_worker_then_reports() -> None:
    state = await run(deps(reviews=[MORE_LOGS, ACCEPT]))

    assert [(f.worker, f.round) for f in state["findings"] if f.round == 1] == [("logs", 1)]
    assert len(state["findings"]) == 4
    assert state["judge_rounds"] == 2
    assert nodes(state).count("judge") == 2
    # Round 1's evidence is checked too, and only once.
    assert [(c.worker, c.round) for c in state["evidence_checks"] if c.round == 1] == [("logs", 1)]
    assert state["report"] == REPORT


async def test_judge_loop_stops_at_the_cap() -> None:
    state = await run(deps(reviews=[MORE_LOGS] * 5, judge_max_iterations=2))

    assert state["judge_rounds"] == 3  # the first review + 2 follow-up rounds
    assert sorted(f.round for f in state["findings"] if f.worker == "logs") == [0, 1, 2]
    assert state["report"] == REPORT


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
    # Nothing to review or report on, so neither model is paid to guess.
    assert "judge" not in nodes(state)
    assert "reporter" not in nodes(state)


async def test_tool_calls_are_streamed_as_events() -> None:
    graph = build_graph(deps())

    events = [
        chunk
        async for chunk in graph.astream(
            {"alert": "5xx", "fired_at": STARTED_AT, "started_at": STARTED_AT},
            stream_mode="custom",
        )
    ]

    assert sorted(e.worker for e in events if isinstance(e, ToolCallEvent)) == [
        "deploy",
        "logs",
        "metrics",
    ]
