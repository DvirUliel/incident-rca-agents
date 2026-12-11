"""Turning LangGraph stream chunks into timeline events."""

import pytest

from investigator.events import PlannerDone, WorkerFinding, from_stream
from investigator.graph.state import Finding, Hypothesis, Task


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


@pytest.mark.parametrize("node", ["worker", "single_agent"])
def test_a_finding_becomes_an_event_whichever_node_made_it(node: str) -> None:
    finding = Finding(
        worker="generalist" if node == "single_agent" else "logs",
        status="failed",
        claim="",
        confidence=0,
        error="timed out",
    )

    assert from_stream("updates", {node: {"findings": [finding]}}) == [
        WorkerFinding(finding=finding)
    ]
