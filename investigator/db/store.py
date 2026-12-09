"""Investigations and their event timelines in Postgres."""

import uuid
from datetime import datetime
from typing import Any, Protocol

from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

from investigator.events import InvestigationEvent, Status
from investigator.run import InvestigationResult


class InvestigationRecord(BaseModel):
    id: uuid.UUID
    alert: str
    fired_at: datetime
    status: Status
    error: str | None
    result: InvestigationResult | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class EventRecord(BaseModel):
    id: int
    investigation_id: uuid.UUID
    event: InvestigationEvent
    created_at: datetime


class InvestigationStore(Protocol):
    """Postgres in production; an in-memory version in the API unit tests."""

    async def create(self, alert: str, fired_at: datetime) -> InvestigationRecord: ...
    async def get(self, id: uuid.UUID) -> InvestigationRecord | None: ...
    async def recent(self, limit: int) -> list[InvestigationRecord]: ...
    async def unfinished(self) -> list[InvestigationRecord]: ...
    async def mark_running(self, id: uuid.UUID) -> None: ...
    async def mark_succeeded(self, id: uuid.UUID, result: InvestigationResult) -> None: ...
    async def mark_failed(self, id: uuid.UUID, error: str) -> None: ...
    async def add_event(self, id: uuid.UUID, event: InvestigationEvent) -> EventRecord: ...
    async def events_after(self, id: uuid.UUID, after: int) -> list[EventRecord]: ...


_COLUMNS = "id, alert, fired_at, status, error, result, created_at, started_at, finished_at"


class PostgresInvestigationStore:
    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def create(self, alert: str, fired_at: datetime) -> InvestigationRecord:
        row = await self._one(
            f"INSERT INTO investigations (id, alert, fired_at, status) "
            f"VALUES (%s, %s, %s, 'queued') RETURNING {_COLUMNS}",
            (uuid.uuid4(), alert, fired_at),
        )
        assert row is not None
        return InvestigationRecord.model_validate(row)

    async def get(self, id: uuid.UUID) -> InvestigationRecord | None:
        row = await self._one(f"SELECT {_COLUMNS} FROM investigations WHERE id = %s", (id,))
        return InvestigationRecord.model_validate(row) if row else None

    async def recent(self, limit: int) -> list[InvestigationRecord]:
        rows = await self._all(
            f"SELECT {_COLUMNS} FROM investigations ORDER BY created_at DESC LIMIT %s", (limit,)
        )
        return [InvestigationRecord.model_validate(r) for r in rows]

    async def unfinished(self) -> list[InvestigationRecord]:
        rows = await self._all(
            f"SELECT {_COLUMNS} FROM investigations "
            "WHERE status IN ('queued', 'running') ORDER BY created_at",
            (),
        )
        return [InvestigationRecord.model_validate(r) for r in rows]

    async def mark_running(self, id: uuid.UUID) -> None:
        await self._execute(
            "UPDATE investigations SET status = 'running', "
            "started_at = coalesce(started_at, now()) WHERE id = %s",
            (id,),
        )

    async def mark_succeeded(self, id: uuid.UUID, result: InvestigationResult) -> None:
        await self._execute(
            "UPDATE investigations SET status = 'succeeded', result = %s, error = NULL, "
            "finished_at = now() WHERE id = %s",
            (Jsonb(result.model_dump(mode="json")), id),
        )

    async def mark_failed(self, id: uuid.UUID, error: str) -> None:
        await self._execute(
            "UPDATE investigations SET status = 'failed', error = %s, finished_at = now() "
            "WHERE id = %s",
            (error, id),
        )

    async def add_event(self, id: uuid.UUID, event: InvestigationEvent) -> EventRecord:
        row = await self._one(
            "INSERT INTO investigation_events (investigation_id, type, data) VALUES (%s, %s, %s) "
            "RETURNING id, investigation_id, data AS event, created_at",
            (id, event.type, Jsonb(event.model_dump(mode="json"))),
        )
        assert row is not None
        return EventRecord.model_validate(row)

    async def events_after(self, id: uuid.UUID, after: int) -> list[EventRecord]:
        # Ids come from one sequence, so they only say "later" within one investigation:
        # its events are written one at a time by a single task, so they commit in order.
        rows = await self._all(
            "SELECT id, investigation_id, data AS event, created_at FROM investigation_events "
            "WHERE investigation_id = %s AND id > %s ORDER BY id",
            (id, after),
        )
        return [EventRecord.model_validate(r) for r in rows]

    async def _one(self, sql: str, params: tuple[Any, ...]) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cursor = await conn.execute(sql, params)
            row: dict[str, Any] | None = await cursor.fetchone()
            return row

    async def _all(self, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        async with self._pool.connection() as conn:
            cursor = await conn.execute(sql, params)
            rows: list[dict[str, Any]] = await cursor.fetchall()
            return rows

    async def _execute(self, sql: str, params: tuple[Any, ...]) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(sql, params)
