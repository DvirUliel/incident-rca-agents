"""The worker loop with a scripted model and fake tools: budget, errors, retries, timeout."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from pydantic import BaseModel

from investigator.graph.prompts import workers as prompts
from investigator.graph.state import Task
from investigator.graph.toolbox import AgentTool
from investigator.graph.workers import ToolCallEvent, WorkerRun
from investigator.tools.errors import ToolError
from tests.investigator.graph.fakes import (
    Script,
    ScriptedChatModel,
    in_order,
    make_settings,
    reply,
    submit,
)

TASK = Task(worker="logs", objective="check orders errors")
STARTED_AT = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


class EchoArgs(BaseModel):
    text: str


class EchoResult(BaseModel):
    echoed: str


def echo_tool(behaviour: Callable[[EchoArgs], EchoResult] | None = None) -> AgentTool:
    async def run(args: EchoArgs) -> BaseModel:
        return behaviour(args) if behaviour else EchoResult(echoed=args.text)

    return AgentTool("echo", "Echo text back.", EchoArgs, run)


def worker(script: Script, tool: AgentTool | None = None, **settings: object) -> WorkerRun:
    return WorkerRun(
        task=TASK,
        alert="5xx on gateway",
        fired_at=STARTED_AT,
        started_at=STARTED_AT,
        model=ScriptedChatModel(script=script),
        tools=[tool or echo_tool()],
        settings=make_settings(**settings),
    )


def last_tool_message(messages: list[BaseMessage]) -> ToolMessage:
    return next(m for m in reversed(messages) if isinstance(m, ToolMessage))


async def test_calls_a_tool_then_submits() -> None:
    events: list[BaseModel] = []
    run = worker(in_order(reply(("echo", {"text": "hi"})), submit("orders is failing")))
    run.emit = events.append

    finding = await run.run()

    assert finding.status == "ok"
    assert finding.claim == "orders is failing"
    assert finding.tool_calls == 1
    assert len(run.llm_calls) == 2
    assert events == [ToolCallEvent(worker="logs", tool="echo", args={"text": "hi"}, ok=True)]


async def test_tool_result_reaches_the_model() -> None:
    def script(messages: list[BaseMessage]) -> AIMessage:
        if not any(isinstance(m, ToolMessage) for m in messages):
            return reply(("echo", {"text": "hi"}))
        assert '"echoed":"hi"' in str(last_tool_message(messages).content)
        return submit()

    assert (await worker(script).run()).status == "ok"


async def test_tool_error_goes_back_to_the_model() -> None:
    def broken(args: EchoArgs) -> EchoResult:
        raise ToolError("invalid LogQL: parse error")

    seen: list[ToolMessage] = []

    def script(messages: list[BaseMessage]) -> AIMessage:
        if not any(isinstance(m, ToolMessage) for m in messages):
            return reply(("echo", {"text": "{bad"}))
        seen.append(last_tool_message(messages))
        return submit()

    finding = await worker(script, echo_tool(broken)).run()

    assert finding.status == "ok"
    assert seen[0].content == "invalid LogQL: parse error"
    assert seen[0].status == "error"


async def test_invalid_arguments_go_back_to_the_model() -> None:
    finding = await worker(in_order(reply(("echo", {"wrong": 1})), submit())).run()

    assert finding.status == "ok"
    assert finding.tool_calls == 1


async def test_budget_forces_a_submission() -> None:
    model_calls: list[list[BaseMessage]] = []

    def always_calls_tools(messages: list[BaseMessage]) -> AIMessage:
        model_calls.append(messages)
        last = messages[-1]
        if isinstance(last, HumanMessage) and last.content == prompts.FINAL_NUDGE:
            return submit()
        return reply(("echo", {"text": "again"}))

    run = worker(always_calls_tools, worker_max_tool_calls=2)
    finding = await run.run()

    assert finding.status == "ok"
    assert finding.tool_calls == 2
    assert run.model.bound_tools[-1] == ["submit_finding"]  # type: ignore[attr-defined]


async def test_parallel_calls_beyond_budget_are_not_run() -> None:
    runs: list[str] = []

    def counting(args: EchoArgs) -> EchoResult:
        runs.append(args.text)
        return EchoResult(echoed=args.text)

    three_calls = reply(("echo", {"text": "1"}), ("echo", {"text": "2"}), ("echo", {"text": "3"}))
    run = worker(in_order(three_calls, submit()), echo_tool(counting), worker_max_tool_calls=2)

    finding = await run.run()

    assert runs == ["1", "2"]
    assert finding.tool_calls == 2


async def test_invalid_submission_can_be_fixed() -> None:
    script = in_order(submit(confidence=1.7), submit(confidence=0.7))

    finding = await worker(script).run()

    assert finding.status == "ok"
    assert finding.confidence == 0.7


async def test_transient_backend_errors_are_retried() -> None:
    attempts: list[int] = []

    def flaky(args: EchoArgs) -> EchoResult:
        attempts.append(1)
        if len(attempts) < 3:
            raise httpx.ConnectError("connection refused")
        return EchoResult(echoed="ok")

    run = worker(in_order(reply(("echo", {"text": "x"})), submit()), echo_tool(flaky))

    assert (await run.run()).status == "ok"
    assert len(attempts) == 3


async def test_backend_outage_fails_the_worker_not_the_run() -> None:
    def down(args: EchoArgs) -> EchoResult:
        raise httpx.ConnectError("connection refused")

    finding = await worker(in_order(reply(("echo", {"text": "x"}))), echo_tool(down)).run()

    assert finding.status == "failed"
    assert finding.error is not None and "ConnectError" in finding.error


async def test_timeout_fails_the_worker() -> None:
    async def slow(args: EchoArgs) -> BaseModel:
        await asyncio.sleep(1)
        return EchoResult(echoed="late")

    tool = AgentTool("echo", "slow", EchoArgs, slow)
    run = worker(in_order(reply(("echo", {"text": "x"}))), tool, worker_timeout_seconds=0.05)

    finding = await run.run()

    assert finding.status == "failed"
    assert finding.error is not None and "timed out" in finding.error


async def test_model_that_never_submits_fails() -> None:
    finding = await worker(lambda _: reply(text="thinking out loud...")).run()

    assert finding.status == "failed"
    assert finding.error == "never submitted a finding"
