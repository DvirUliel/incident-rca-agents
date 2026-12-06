from typing import Any

from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel

from investigator.config import Effort, Settings
from investigator.graph.state import LLMCall


class MissingApiKeyError(RuntimeError):
    pass


def chat_model(settings: Settings, model: str, effort: Effort) -> ChatAnthropic:
    if settings.anthropic_api_key is None:
        raise MissingApiKeyError("ANTHROPIC_API_KEY is not set (add it to .env)")
    return ChatAnthropic(
        model=model,
        api_key=settings.anthropic_api_key,
        effort=effort,
        max_tokens=16_000,
        max_retries=settings.llm_max_retries,  # the SDK backs off on 429/5xx
    )


def usage(node: str, message: AIMessage) -> LLMCall:
    meta = message.usage_metadata or {"input_tokens": 0, "output_tokens": 0}
    return LLMCall(
        node=node,
        model=str(message.response_metadata.get("model_name", "unknown")),
        input_tokens=meta["input_tokens"],
        output_tokens=meta["output_tokens"],
    )


async def structured[T: BaseModel](
    model: BaseChatModel, schema: type[T], messages: list[BaseMessage], node: str
) -> tuple[T, LLMCall]:
    """One call that must return `schema`, via Claude's native structured outputs.

    `json_schema` instead of the default `function_calling`: the latter forces a tool call,
    which Sonnet 5.5 rejects. `include_raw` keeps the raw message so we can count tokens.
    """
    runnable = model.with_structured_output(schema, method="json_schema", include_raw=True)
    result: dict[str, Any] = await runnable.ainvoke(messages)  # type: ignore[assignment]
    if result["parsing_error"] is not None:
        raise result["parsing_error"]
    return result["parsed"], usage(node, result["raw"])
