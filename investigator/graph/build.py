"""Wires the nodes into a graph: Planner -> 3 workers in parallel -> Reporter."""

from typing import Any

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from investigator.graph.deps import Deps
from investigator.graph.planner import plan
from investigator.graph.reporter import report
from investigator.graph.state import InvestigationState, WorkerInput
from investigator.graph.workers import WorkerRun


def build_graph(deps: Deps) -> CompiledStateGraph[InvestigationState, Any, Any, Any]:
    async def planner(state: InvestigationState) -> dict[str, Any]:
        return await plan(state, deps)

    def dispatch(state: InvestigationState) -> list[Send]:
        # One Send per task: LangGraph runs all of them in parallel in the next step.
        return [
            Send(
                "worker",
                WorkerInput(task=task, alert=state["alert"], started_at=state["started_at"]),
            )
            for task in state["tasks"]
        ]

    async def worker(state: WorkerInput) -> dict[str, Any]:
        task = state["task"]
        run = WorkerRun(
            task=task,
            alert=state["alert"],
            started_at=state["started_at"].isoformat(),
            model=deps.worker_model,
            tools=list(deps.toolbox(state["started_at"])[task.worker]),
            settings=deps.settings,
            emit=get_stream_writer(),
        )
        finding = await run.run()
        # Returned as one-item lists: the reducers on the state append them.
        return {"findings": [finding], "usage": run.llm_calls}

    async def reporter(state: InvestigationState) -> dict[str, Any]:
        return await report(state, deps)

    graph = StateGraph(InvestigationState)
    graph.add_node("planner", planner)
    graph.add_node("worker", worker, input_schema=WorkerInput)
    graph.add_node("reporter", reporter)
    graph.add_edge(START, "planner")
    graph.add_conditional_edges("planner", dispatch, ["worker"])
    # The reporter waits until every parallel worker run has finished.
    graph.add_edge("worker", "reporter")
    graph.add_edge("reporter", END)
    return graph.compile()
