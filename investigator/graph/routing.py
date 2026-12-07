"""Where the graph goes next. Routing functions only read the state, they never change it."""

from typing import Literal

from langgraph.types import Send

from investigator.graph.state import InvestigationState, Task, WorkerInput


def worker_input(state: InvestigationState, task: Task, round_: int) -> WorkerInput:
    return WorkerInput(
        task=task,
        alert=state["alert"],
        fired_at=state["fired_at"],
        started_at=state["started_at"],
        round=round_,
    )


def fan_out(state: InvestigationState) -> list[Send]:
    """After the Planner: one worker run per task, all in parallel (round 0)."""
    return [Send("worker", worker_input(state, task, 0)) for task in state["tasks"]]


def after_judge(state: InvestigationState, max_rounds: int) -> Literal["reporter"] | list[Send]:
    """After the Judge: write the report, or send the Judge's follow-ups to the workers.

    At most `max_rounds` follow-up rounds, so the loop always ends.
    """
    verdict = state["verdict"]
    rounds = state["judge_rounds"]

    if verdict.decision == "accept" or not verdict.follow_ups or rounds > max_rounds:
        return "reporter"

    return [Send("worker", worker_input(state, task, rounds)) for task in verdict.follow_ups]
