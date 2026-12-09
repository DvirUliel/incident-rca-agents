"""A crash in the middle of an investigation, then a resume from the Postgres checkpoint."""

import asyncio
import uuid
from collections import Counter
from typing import Any

import httpx
import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

from investigator.db.checkpoints import make_checkpointer
from investigator.graph.deps import Deps
from investigator.graph.state import WORKER_KINDS, WorkerKind
from investigator.graph.toolbox import AgentTool, Toolbox
from investigator.run import investigate
from tests.investigator.graph.fakes import make_settings
from tests.investigator.graph.test_graph import REPORT, STARTED_AT, Args, Result, deps

pytestmark = pytest.mark.integration


@pytest.fixture
async def checkpointer(db_pool: AsyncConnectionPool[Any]) -> AsyncPostgresSaver:
    saver = make_checkpointer(db_pool)
    await saver.setup()
    return saver


class Backends:
    """Fake tools that count their calls. The deploy tool hangs until released."""

    def __init__(self) -> None:
        self.calls: Counter[str] = Counter()
        self.deploy_released = asyncio.Event()

    def toolbox(self) -> Toolbox:
        def tool(kind: WorkerKind) -> AgentTool:
            async def run(args: Args) -> BaseModel:
                self.calls[kind] += 1
                if kind == "deploy":
                    await self.deploy_released.wait()
                return Result(rows=1)

            return AgentTool(f"{kind}_tool", "fake", Args, run, query_arg="q")

        return {kind: [tool(kind)] for kind in WORKER_KINDS}

    def deps(self, client: httpx.AsyncClient) -> Deps:
        return Deps(**{**deps().__dict__, "toolbox": lambda now, fired_at: self.toolbox()})


async def test_a_resumed_run_skips_the_steps_and_workers_that_had_finished(
    checkpointer: AsyncPostgresSaver,
) -> None:
    thread_id = str(uuid.uuid4())
    backends = Backends()
    findings_seen: list[str] = []
    logs_and_metrics_done = asyncio.Event()

    async def on_event(mode: str, chunk: Any) -> None:
        if mode == "updates" and "worker" in chunk:
            findings_seen.append(chunk["worker"]["findings"][0].worker)
            if sorted(findings_seen) == ["logs", "metrics"]:
                logs_and_metrics_done.set()

    async def run() -> Any:
        return await investigate(
            "5xx on gateway",
            STARTED_AT,
            make_settings(),
            on_event,
            thread_id=thread_id,
            checkpointer=checkpointer,
            build=backends.deps,
        )

    # 1. Logs and metrics finish; deploy hangs; then the process "crashes".
    crashed = asyncio.create_task(run())
    await asyncio.wait_for(logs_and_metrics_done.wait(), 5)
    crashed.cancel()
    with pytest.raises(asyncio.CancelledError):
        await crashed

    # 2. A new process continues the same thread.
    backends.deploy_released.set()
    findings_seen.clear()
    result = await run()

    # LangGraph reports the restored logs and metrics findings again (the API filters
    # these out of the timeline), plus the deploy finding that is new.
    assert sorted(findings_seen) == ["deploy", "logs", "metrics"]

    assert result.report == REPORT
    assert sorted(f.worker for f in result.findings) == ["deploy", "logs", "metrics"]
    # Each worker calls its tool once and the Judge re-runs each cited query once. Logs and
    # metrics were saved as finished, so only the deploy worker ran again.
    assert backends.calls == {"logs": 1 + 1, "metrics": 1 + 1, "deploy": 2 + 1}
    # The planner was not paid for twice, and usage from before the crash is kept.
    assert [c.node for c in result.usage].count("planner") == 1


async def test_a_finished_run_is_returned_without_running_again(
    checkpointer: AsyncPostgresSaver,
) -> None:
    thread_id = str(uuid.uuid4())
    backends = Backends()
    backends.deploy_released.set()

    async def run() -> Any:
        return await investigate(
            "5xx on gateway",
            STARTED_AT,
            make_settings(),
            thread_id=thread_id,
            checkpointer=checkpointer,
            build=backends.deps,
        )

    first = await run()
    second = await run()

    assert second.report == first.report
    assert sum(backends.calls.values()) == 3 + 3  # 3 workers + 3 Judge re-runs, once
