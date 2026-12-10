"""Wires the nodes: Planner -> workers in parallel -> Judge -> (follow-ups | Reporter).

Two reduced designs exist only for the comparison study (D44): without the Judge, and a
single agent with every tool. All three end with the same Reporter.
"""

from functools import partial
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from investigator.graph.deps import Deps
from investigator.graph.judge import judge
from investigator.graph.planner import plan
from investigator.graph.prompts import workers as worker_prompts
from investigator.graph.reporter import report
from investigator.graph.routing import after_judge, fan_out
from investigator.graph.state import WORKER_KINDS, InvestigationState, Task, WorkerInput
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

    async def single_agent(state: InvestigationState) -> dict[str, Any]:
        kits = deps.toolbox(state["started_at"], state["fired_at"])
        objective = worker_prompts.GENERALIST_OBJECTIVE.format(
            topology=deps.topology.model_dump_json(indent=2)
        )
        specialists = len(WORKER_KINDS)
        run = WorkerRun(
            task=Task(worker="generalist", objective=objective),
            alert=state["alert"],
            fired_at=state["fired_at"],
            started_at=state["started_at"],
            # The strong model, since this one agent does the planning and reasoning too.
            model=deps.planner_model,
            tools=[tool for kit in kits.values() for tool in kit],
            settings=deps.settings,
            emit=get_stream_writer(),
            # The same total budget the three specialists share in one round.
            max_tool_calls=deps.settings.worker_max_tool_calls * specialists,
            timeout_s=deps.settings.worker_timeout_seconds * specialists,
        )
        finding = await run.run()
        return {"findings": [finding], "usage": run.llm_calls}

    graph = StateGraph(InvestigationState)
    graph.add_node("reporter", reporter)
    graph.add_edge("reporter", END)

    if deps.settings.pipeline == "single_agent":
        graph.add_node("single_agent", single_agent)
        graph.add_edge(START, "single_agent")
        graph.add_edge("single_agent", "reporter")
        return graph.compile(checkpointer=checkpointer)

    graph.add_node("planner", planner)
    graph.add_node("worker", worker, input_schema=WorkerInput)
    graph.add_edge(START, "planner")
    graph.add_conditional_edges("planner", fan_out, ["worker"])

    if deps.settings.pipeline == "no_judge":
        graph.add_edge("worker", "reporter")
        return graph.compile(checkpointer=checkpointer)

    graph.add_node("judge", judge_node)
    # The Judge waits until every parallel worker run in the round has finished.
    graph.add_edge("worker", "judge")
    graph.add_conditional_edges(
        "judge",
        partial(after_judge, max_rounds=deps.settings.judge_max_iterations),
        ["worker", "reporter"],
    )
    # With a checkpointer the state is saved after every superstep, so a run can resume.
    return graph.compile(checkpointer=checkpointer)
