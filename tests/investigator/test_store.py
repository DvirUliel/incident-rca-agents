"""The Postgres store and migrations, against the real rca-db."""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from psycopg_pool import AsyncConnectionPool

from investigator.db.migrations import migrate
from investigator.db.store import PostgresInvestigationStore
from investigator.events import InvestigationEvent, PlannerDone, StatusChanged, WorkerToolCall
from investigator.graph.state import Hypothesis
from tests.investigator.api.fakes import ScriptedInvestigation

pytestmark = pytest.mark.integration

FIRED_AT = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)


@pytest.fixture
def store(db_pool: AsyncConnectionPool[Any]) -> PostgresInvestigationStore:
    return PostgresInvestigationStore(db_pool)


async def test_migrations_run_once(db_pool: AsyncConnectionPool[Any]) -> None:
    async with db_pool.connection() as conn:
        # The fixture already migrated; a second start (or replica) applies nothing.
        assert await migrate(conn) == []


async def test_an_investigation_goes_from_queued_to_succeeded(
    store: PostgresInvestigationStore,
) -> None:
    created = await store.create("5xx on gateway", FIRED_AT)
    assert created.status == "queued"
    assert created.fired_at == FIRED_AT

    await store.mark_running(created.id)
    running = await store.get(created.id)
    assert running is not None and running.status == "running"
    assert running.started_at is not None

    investigation = ScriptedInvestigation()
    result = await investigation(created, _ignore)
    await store.mark_succeeded(created.id, result)

    done = await store.get(created.id)
    assert done is not None
    assert done.status == "succeeded"
    assert done.result == result  # JSONB round trip back into the typed model
    assert done.finished_at is not None


async def test_failed_keeps_the_error(store: PostgresInvestigationStore) -> None:
    created = await store.create("5xx", FIRED_AT)
    await store.mark_failed(created.id, "timed out after 600s")

    failed = await store.get(created.id)
    assert failed is not None
    assert (failed.status, failed.error, failed.result) == ("failed", "timed out after 600s", None)


async def test_resuming_keeps_the_first_start_time(store: PostgresInvestigationStore) -> None:
    created = await store.create("5xx", FIRED_AT)
    await store.mark_running(created.id)
    first = await store.get(created.id)
    await asyncio.sleep(0.01)
    await store.mark_running(created.id)

    again = await store.get(created.id)
    assert first is not None and again is not None
    assert again.started_at == first.started_at


async def test_recent_and_unfinished(store: PostgresInvestigationStore) -> None:
    old = await store.create("old", FIRED_AT)
    await store.mark_failed(old.id, "boom")
    running = await store.create("running", FIRED_AT)
    await store.mark_running(running.id)
    queued = await store.create("queued", FIRED_AT)

    assert [r.id for r in await store.recent(limit=2)] == [queued.id, running.id]
    assert [r.id for r in await store.unfinished()] == [running.id, queued.id]
    assert await store.get(uuid.uuid4()) is None


async def test_events_come_back_typed_and_in_order(store: PostgresInvestigationStore) -> None:
    created = await store.create("5xx", FIRED_AT)
    other = await store.create("other", FIRED_AT)
    sent: list[InvestigationEvent] = [
        StatusChanged(status="running"),
        PlannerDone(hypotheses=[Hypothesis(service="payments", description="bad deploy")]),
        WorkerToolCall(worker="logs", tool="loki_query", args={"logql": "{x}"}, ok=True),
    ]
    for event in sent:
        await store.add_event(created.id, event)
        await store.add_event(other.id, StatusChanged(status="running"))

    events = await store.events_after(created.id, after=0)
    assert [e.event for e in events] == sent
    assert [e.event for e in await store.events_after(created.id, after=events[0].id)] == sent[1:]


async def test_deleting_an_investigation_deletes_its_events(
    store: PostgresInvestigationStore, db_pool: AsyncConnectionPool[Any]
) -> None:
    created = await store.create("5xx", FIRED_AT)
    await store.add_event(created.id, StatusChanged(status="queued"))

    async with db_pool.connection() as conn:
        await conn.execute("DELETE FROM investigations WHERE id = %s", (created.id,))

    assert await store.events_after(created.id, after=0) == []


async def _ignore(mode: str, chunk: Any) -> None:
    pass
