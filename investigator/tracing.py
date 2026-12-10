"""Optional tracing of each investigation to Langfuse (D43)."""

import asyncio
import logging
from functools import lru_cache

from langchain_core.runnables import RunnableConfig
from langfuse import Langfuse, is_langfuse_span
from langfuse.langchain import CallbackHandler

from investigator.config import Settings

log = logging.getLogger(__name__)


@lru_cache
def _client(public_key: str, secret_key: str, base_url: str) -> Langfuse:
    # One client per process: it owns the background thread that sends traces.
    return Langfuse(
        public_key=public_key,
        secret_key=secret_key,
        base_url=base_url,
        # Only the spans our LangChain callback makes. The Anthropic SDK also emits its own
        # OpenTelemetry span per API call; those have no link to the investigation and showed
        # up as a second, empty trace for every model call.
        should_export_span=is_langfuse_span,
    )


def langfuse_client(settings: Settings) -> Langfuse | None:
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        return None
    return _client(
        settings.langfuse_public_key,
        settings.langfuse_secret_key.get_secret_value(),
        settings.langfuse_base_url,
    )


def trace_config(settings: Settings, session_id: str) -> RunnableConfig:
    """The run config that makes LangGraph report every node, model call and tool to Langfuse.

    The session is the investigation's id, so a run resumed after a crash joins the same session.
    """
    if langfuse_client(settings) is None:
        return {}
    return {
        "callbacks": [CallbackHandler(public_key=settings.langfuse_public_key)],
        "run_name": "investigation",
        "metadata": {"langfuse_session_id": session_id, "langfuse_tags": ["investigation"]},
    }


async def flush_traces(settings: Settings) -> None:
    """Send buffered traces now, so a short-lived process (CLI, evals) doesn't exit without them."""
    client = langfuse_client(settings)
    if client is None:
        return
    try:
        # flush() blocks on network I/O, so it runs off the event loop.
        await asyncio.to_thread(client.flush)
    except Exception:
        # Tracing must never fail an investigation.
        log.warning("could not send traces to Langfuse", exc_info=True)
