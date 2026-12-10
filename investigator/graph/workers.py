"""The worker loop: a small ReAct agent (think, call a tool, read the result, repeat).

Written by hand instead of using a prebuilt agent so the limits the project depends on are
explicit: a tool-call budget, a timeout, retries for flaky backends, and a failed Finding
instead of an exception when anything goes wrong.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.messages.tool import ToolCall
from pydantic import BaseModel, ValidationError

from investigator.config import Settings
from investigator.graph.llm import usage
from investigator.graph.prompts import workers as prompts
from investigator.graph.render import timing_text
from investigator.graph.state import (
    Finding,
    FindingSubmission,
    LLMCall,
    Task,
    ToolRecord,
    WorkerKind,
)
from investigator.graph.toolbox import AgentTool
from investigator.tools.errors import ToolError

logger = logging.getLogger(__name__)

SUBMIT = "submit_finding"
SUBMIT_TOOL = {
    "name": SUBMIT,
    "description": "Submit your finding. Call this exactly once, when you are done.",
    "input_schema": FindingSubmission.model_json_schema(),
}

Emit = Callable[[BaseModel], None]


class ToolCallEvent(BaseModel):
    """Streamed to the CLI and the UI while a worker runs."""

    worker: WorkerKind
    tool: str
    args: dict[str, Any]
    ok: bool


@dataclass
class WorkerRun:
    task: Task
    alert: str
    fired_at: datetime
    started_at: datetime
    model: BaseChatModel
    tools: list[AgentTool]
    settings: Settings
    round: int = 0
    emit: Emit = lambda _: None
    # Overrides of the per-worker limits in settings (the single agent gets all three workers').
    max_tool_calls: int | None = None
    timeout_s: float | None = None
    llm_calls: list[LLMCall] = field(default_factory=list)
    tool_calls: int = 0
    # Successful calls only: they are what evidence may cite.
    calls: list[ToolRecord] = field(default_factory=list)

    @property
    def budget(self) -> int:
        return self.max_tool_calls or self.settings.worker_max_tool_calls

    @property
    def timeout(self) -> float:
        return self.timeout_s or self.settings.worker_timeout_seconds

    async def run(self) -> Finding:
        try:
            async with asyncio.timeout(self.timeout):
                return await self._loop()
        except TimeoutError:
            return self._failed(f"timed out after {self.timeout:g}s")
        except Exception as exc:
            # One broken worker must not take down the investigation.
            logger.exception("worker %s failed", self.task.worker)
            return self._failed(f"{type(exc).__name__}: {exc}")

    async def _loop(self) -> Finding:
        budget = self.budget
        with_tools = self.model.bind_tools([t.spec() for t in self.tools] + [SUBMIT_TOOL])
        submit_only = self.model.bind_tools([SUBMIT_TOOL])
        messages: list[BaseMessage] = [
            SystemMessage(prompts.system_prompt(self.task.worker)),
            HumanMessage(
                prompts.USER.format(
                    alert=self.alert,
                    timing=timing_text(self.fired_at, self.started_at),
                    objective=self.task.objective,
                )
            ),
        ]
        # A few turns beyond the tool budget, so the model can still submit (or fix a
        # rejected submission) after its last tool call.
        for _ in range(budget + 3):
            model = with_tools if self.tool_calls < budget else submit_only
            reply = await model.ainvoke(messages)
            assert isinstance(reply, AIMessage)
            self.llm_calls.append(usage(f"worker:{self.task.worker}", reply))
            messages.append(reply)

            if not reply.tool_calls:
                messages.append(HumanMessage(prompts.NO_TOOL_NUDGE))
                continue
            for call in reply.tool_calls:
                if call["name"] == SUBMIT:
                    try:
                        submission = FindingSubmission.model_validate(call["args"])
                    except ValidationError as exc:
                        messages.append(_tool_message(call, f"Invalid finding: {exc}", ok=False))
                        continue
                    return Finding(
                        worker=self.task.worker,
                        status="ok",
                        round=self.round,
                        tool_calls=self.tool_calls,
                        calls=self.calls,
                        **submission.model_dump(),
                    )
                messages.append(await self._call_tool(call))
            if self.tool_calls >= budget:
                messages.append(HumanMessage(prompts.FINAL_NUDGE))

        return self._failed("never submitted a finding")

    async def _call_tool(self, call: ToolCall) -> ToolMessage:
        if self.tool_calls >= self.budget:
            # Every tool call needs an answer, even the ones we refuse to run.
            return _tool_message(call, "Tool budget used up; this call was not run.", ok=False)
        self.tool_calls += 1
        content, ok = await self._execute(call)
        self.emit(
            ToolCallEvent(worker=self.task.worker, tool=call["name"], args=call["args"], ok=ok)
        )
        return _tool_message(call, content, ok)

    async def _execute(self, call: ToolCall) -> tuple[str, bool]:
        """Runs one tool call. Mistakes the model can fix go back to it as an error message."""
        tool = next((t for t in self.tools if t.name == call["name"]), None)
        if tool is None:
            return f"Unknown tool {call['name']!r}.", False
        try:
            args = tool.args_schema.model_validate(call["args"])
        except ValidationError as exc:
            return f"Invalid arguments: {exc}", False
        try:
            result = await with_retries(lambda: tool.run(args), self.settings)
        except ToolError as exc:
            return str(exc), False
        self.calls.append(ToolRecord(tool=tool.name, args=args.model_dump(mode="json")))
        return result.model_dump_json(), True

    def _failed(self, error: str) -> Finding:
        return Finding(
            worker=self.task.worker,
            status="failed",
            round=self.round,
            error=error,
            tool_calls=self.tool_calls,
        )


async def with_retries[T](call: Callable[[], Awaitable[T]], settings: Settings) -> T:
    """Retries transient backend failures (connection errors, 5xx) with exponential backoff."""
    for attempt in range(settings.tool_retry_attempts - 1):
        try:
            return await call()
        except httpx.HTTPError as exc:
            logger.warning("tool call failed (attempt %d): %s", attempt + 1, exc)
            await asyncio.sleep(settings.tool_retry_base_delay_s * 2**attempt)
    return await call()


def _tool_message(call: ToolCall, content: str, ok: bool) -> ToolMessage:
    return ToolMessage(content, tool_call_id=call["id"], status="success" if ok else "error")
