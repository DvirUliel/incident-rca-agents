"""Routing after the Planner and after the Judge (the feedback loop and its cap)."""

from datetime import UTC, datetime

from langgraph.types import Send

from investigator.graph.routing import after_judge, fan_out
from investigator.graph.state import InvestigationState, JudgeReview, Task

STARTED_AT = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
FOLLOW_UPS = [
    Task(worker="metrics", objective="compare payments latency before and after 12:00"),
    Task(worker="logs", objective="find the first error in orders"),
]


def state(verdict: JudgeReview, judge_rounds: int) -> InvestigationState:
    return {
        "alert": "5xx on gateway",
        "fired_at": STARTED_AT,
        "started_at": STARTED_AT,
        "verdict": verdict,
        "judge_rounds": judge_rounds,
    }


def needs_more(follow_ups: list[Task] = FOLLOW_UPS) -> JudgeReview:
    return JudgeReview(decision="needs_more", assessment="unclear", follow_ups=follow_ups)


def test_planner_tasks_fan_out_as_round_zero() -> None:
    tasks = [Task(worker="logs", objective="a"), Task(worker="deploy", objective="b")]
    sends = fan_out(
        {"alert": "5xx", "fired_at": STARTED_AT, "started_at": STARTED_AT, "tasks": tasks}
    )

    assert [(s.node, s.arg["task"], s.arg["round"]) for s in sends] == [
        ("worker", tasks[0], 0),
        ("worker", tasks[1], 0),
    ]


def test_accept_goes_to_the_reporter() -> None:
    verdict = JudgeReview(decision="accept", assessment="payments deploy")
    assert after_judge(state(verdict, judge_rounds=1), max_rounds=2) == "reporter"


def test_needs_more_sends_each_follow_up_to_its_worker() -> None:
    sends = after_judge(state(needs_more(), judge_rounds=1), max_rounds=2)

    assert isinstance(sends, list)
    assert all(isinstance(s, Send) and s.node == "worker" for s in sends)
    assert [s.arg["task"] for s in sends] == FOLLOW_UPS
    # The Judge has reviewed once, so these workers run round 1.
    assert {s.arg["round"] for s in sends} == {1}
    assert {s.arg["alert"] for s in sends} == {"5xx on gateway"}


def test_second_follow_up_round_is_still_allowed() -> None:
    sends = after_judge(state(needs_more(), judge_rounds=2), max_rounds=2)

    assert isinstance(sends, list)
    assert {s.arg["round"] for s in sends} == {2}


def test_cap_reached_goes_to_the_reporter_even_if_the_judge_wants_more() -> None:
    assert after_judge(state(needs_more(), judge_rounds=3), max_rounds=2) == "reporter"


def test_zero_rounds_allowed_means_no_follow_ups_at_all() -> None:
    assert after_judge(state(needs_more(), judge_rounds=1), max_rounds=0) == "reporter"


def test_needs_more_without_follow_ups_goes_to_the_reporter() -> None:
    # Returning an empty list of Sends would end the graph without a report.
    assert after_judge(state(needs_more([]), judge_rounds=1), max_rounds=2) == "reporter"
