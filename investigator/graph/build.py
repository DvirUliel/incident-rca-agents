"""Wires the nodes: Planner -> workers in parallel -> Judge -> (follow-ups | Reporter)."""

from functools import partial
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from investigator.graph.deps import Deps
from investigator.graph.judge import judge
from investigator.graph.planner import plan
from investigator.graph.reporter import report
from investigator.graph.routing import after_judge, fan_out
from investigator.graph.state import InvestigationState, WorkerInput
from investigator.graph.workers import WorkerRun


def build_graph(
    deps: Deps, checkpointer: BaseCheckpointSaver[Any] | None = None
) -> CompiledStateGraph[InvestigationState, Any, Any, Any]:
    async def planner(state: InvestigationState) -> dict[str, Any]:
        return await plan(state, deps)

    async def worker(state: WorkerInput) -> dict[str, Any]:
        task = state["task"]
        run = WorkerRun(
            task=task,
            alert=state["alert"],
            fired_at=state["fired_at"],
            started_at=state["started_at"],
            model=deps.worker_model,
            tools=list(deps.toolbox(state["started_at"], state["fired_at"])[task.worker]),
            settings=deps.settings,
            round=state["round"],
            emit=get_stream_writer(),
        )
        finding = await run.run()
        # Returned as one-item lists: the reducers on the state append them.
        return {"findings": [finding], "usage": run.llm_calls}

    async def judge_node(state: InvestigationState) -> dict[str, Any]:
        return await judge(state, deps)

    async def reporter(state: InvestigationState) -> dict[str, Any]:
        return await report(state, deps)

    graph = StateGraph(InvestigationState)
    graph.add_node("planner", planner)
    graph.add_node("worker", worker, input_schema=WorkerInput)
    graph.add_node("judge", judge_node)
    graph.add_node("reporter", reporter)
    graph.add_edge(START, "planner")
    graph.add_conditional_edges("planner", fan_out, ["worker"])
    # The Judge waits until every parallel worker run in the round has finished.
    graph.add_edge("worker", "judge")
    graph.add_conditional_edges(
        "judge",
        partial(after_judge, max_rounds=deps.settings.judge_max_iterations),
        ["worker", "reporter"],
    )
    graph.add_edge("reporter", END)
    # With a checkpointer the state is saved after every superstep, so a run can resume.
    return graph.compile(checkpointer=checkpointer)
