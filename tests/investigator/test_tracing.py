from langfuse.langchain import CallbackHandler

from investigator.tracing import flush_traces, trace_config
from tests.investigator.graph.fakes import make_settings


def test_tracing_is_off_without_keys() -> None:
    assert trace_config(make_settings(), "inv-1") == {}


async def test_flush_without_keys_does_nothing() -> None:
    await flush_traces(make_settings())


def test_with_keys_every_run_reports_to_langfuse_in_its_own_session() -> None:
    settings = make_settings(
        langfuse_public_key="pk-lf-test",
        langfuse_secret_key="sk-lf-test",
        # Nothing is sent here, but never point a test at the real service.
        langfuse_base_url="http://localhost:9",
    )

    config = trace_config(settings, "inv-1")

    callbacks = config["callbacks"]
    assert isinstance(callbacks, list) and isinstance(callbacks[0], CallbackHandler)
    assert config["metadata"]["langfuse_session_id"] == "inv-1"
