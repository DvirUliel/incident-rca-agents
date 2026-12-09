"""Turning LangGraph stream chunks into timeline events."""

from investigator.events import PlannerDone, from_stream
from investigator.graph.state import Hypothesis, Task


def test_the_planner_event_carries_each_workers_task() -> None:
    hypotheses = [Hypothesis(service="payments", description="bad deploy")]
    tasks = [
        Task(worker="logs", objective="payments errors"),
        Task(worker="deploy", objective="recent"),
    ]

    [event] = from_stream("updates", {"planner": {"hypotheses": hypotheses, "tasks": tasks}})

    assert event == PlannerDone(hypotheses=hypotheses, tasks=tasks)


def test_events_saved_before_tasks_existed_still_load() -> None:
    old = PlannerDone.model_validate({"type": "planner.hypotheses", "hypotheses": []})

    assert old.tasks == []
