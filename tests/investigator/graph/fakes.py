"""A scripted chat model and fake tools, so graph tests never call the Claude API."""

from collections.abc import Callable, Sequence
from itertools import count
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel

from investigator.config import Settings

_ids = count()
Script = Callable[[list[BaseMessage]], AIMessage]


def reply(*calls: tuple[str, dict[str, Any]], text: str = "") -> AIMessage:
    """An AI message that makes the given tool calls."""
    return AIMessage(
        content=text,
        tool_calls=[
            {"name": name, "args": args, "id": f"call_{next(_ids)}", "type": "tool_call"}
            for name, args in calls
        ],
        usage_metadata={"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100},
        response_metadata={"model_name": "claude-haiku-5-5"},
    )


def submit(claim: str = "found it", confidence: float = 0.9) -> AIMessage:
    evidence = [{"tool": "echo", "query": "q", "snippet": "s"}]
    return reply(
        ("submit_finding", {"claim": claim, "confidence": confidence, "evidence": evidence})
    )


def in_order(*replies: AIMessage) -> Script:
    remaining = list(replies)
    return lambda _: remaining.pop(0)


class ScriptedChatModel(BaseChatModel):
    script: Script = in_order()
    # schema class name -> output, or a list of outputs returned one per call
    structured_outputs: dict[str, BaseModel | list[BaseModel]] = {}
    bound_tools: list[list[str]] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self.script(messages))])

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "ScriptedChatModel":
        self.bound_tools.append([t["name"] for t in tools])
        return self

    def with_structured_output(  # type: ignore[override]
        self, schema: type[BaseModel], **kwargs: Any
    ) -> Runnable[Any, dict[str, Any]]:
        raw = AIMessage(
            content="",
            usage_metadata={"input_tokens": 2000, "output_tokens": 500, "total_tokens": 2500},
            response_metadata={"model_name": "claude-sonnet-5-5"},
        )
        outputs = self.structured_outputs[schema.__name__]
        output = outputs.pop(0) if isinstance(outputs, list) else outputs
        return RunnableLambda(lambda _: {"raw": raw, "parsed": output, "parsing_error": None})


def make_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "tool_retry_base_delay_s": 0,
        "worker_timeout_seconds": 5,
        # Tests never send traces, even if the shell exports Langfuse keys.
        "langfuse_public_key": None,
        "langfuse_secret_key": None,
    }
    return Settings(_env_file=None, **(defaults | overrides))
