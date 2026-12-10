"""The two reduced designs of the comparison study (D44), with the same fakes as test_graph."""

from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from investigator.graph import llm
from investigator.graph import reporter as reporter_module
from investigator.graph.deps import Deps
from investigator.graph.prompts import reporter as reporter_prompts
from investigator.graph.prompts.workers import FINAL_NUDGE
from investigator.graph.state import WORKER_KINDS
from tests.investigator.graph.fakes import ScriptedChatModel, reply
from tests.investigator.graph.test_graph import REPORT, deps, nodes, run


def generalist_script(messages: list[BaseMessage]) -> AIMessage:
    """Calls the specialists' tools in turn until the budget runs out, then submits."""
    last = messages[-1]
    if isinstance(last, HumanMessage) and last.content == FINAL_NUDGE:
        evidence = [{"tool": "logs_tool", "query": "x", "snippet": "1"}]
        return reply(
            ("submit_finding", {"claim": "payments", "confidence": 0.7, "evidence": evidence})
        )
    kind = WORKER_KINDS[sum(isinstance(m, AIMessage) for m in messages) % len(WORKER_KINDS)]
    return reply((f"{kind}_tool", {"q": "x"}))


def single_agent_deps(**settings: Any) -> Deps:
    base = deps(pipeline="single_agent", **settings)
    return Deps(**{**base.__dict__, "planner_model": ScriptedChatModel(script=generalist_script)})


async def test_no_judge_goes_from_the_workers_straight_to_the_reporter() -> None:
    state = await run(deps(pipeline="no_judge"))

    assert sorted(f.worker for f in state["findings"]) == ["deploy", "logs", "metrics"]
    assert "judge" not in nodes(state)
    assert not state.get("evidence_checks")
    assert state["report"] == REPORT


async def test_single_agent_uses_every_tool_with_the_three_workers_budget() -> None:
    state = await run(single_agent_deps(worker_max_tool_calls=2))

    [finding] = state["findings"]
    assert finding.worker == "generalist"
    assert finding.status == "ok"
    assert finding.tool_calls == 2 * 3
    assert {call.tool for call in finding.calls} == {"logs_tool", "metrics_tool", "deploy_tool"}
    assert "planner" not in nodes(state) and "judge" not in nodes(state)
    assert state["report"] == REPORT


async def test_without_a_judge_the_reporter_is_not_told_evidence_was_verified(
    monkeypatch: Any,
) -> None:
    seen: list[list[BaseMessage]] = []
    real = llm.structured

    async def spy(model: Any, schema: Any, messages: list[BaseMessage], node: str) -> Any:
        seen.append(messages)
        return await real(model, schema, messages, node)

    monkeypatch.setattr(reporter_module, "structured", spy)

    await run(deps(pipeline="no_judge"))
    await run(deps())

    unreviewed, reviewed = seen
    assert unreviewed[0].content == reporter_prompts.SYSTEM_UNREVIEWED
    assert "UNCHECKED" in str(unreviewed[1].content)
    assert reviewed[0].content == reporter_prompts.SYSTEM
    assert "verified evidence only" in str(reviewed[1].content)
