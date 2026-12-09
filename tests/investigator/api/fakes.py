"""An in-memory store and a scripted investigation, for API tests without Postgres or LLMs."""

import asyncio
import uuid
from datetime import UTC, datetime
from itertools import count

from investigator.db.store import EventRecord, InvestigationRecord
from investigator.events import InvestigationEvent
from investigator.graph.state import Finding, Hypothesis
from investigator.graph.workers import ToolCallEvent
from investigator.run import InvestigationResult, OnEvent
from tests.investigator.graph.test_graph import REPORT


class MemoryStore:
    def __init__(self) -> None:
        self.records: dict[uuid.UUID, InvestigationRecord] = {}
        self.events: list[EventRecord] = []
        self._ids = count(1)

    async def create(self, alert: str, fired_at: datetime) -> InvestigationRecord:
        record = InvestigationRecord(
            id=uuid.uuid4(),
            alert=alert,
            fired_at=fired_at,
            status="queued",
            error=None,
            result=None,
            created_at=datetime.now(UTC),
            started_at=None,
            finished_at=None,
        )
        self.records[record.id] = record
        return record

    async def get(self, id: uuid.UUID) -> InvestigationRecord | None:
        return self.records.get(id)

    async def recent(self, limit: int) -> list[InvestigationRecord]:
        return sorted(self.records.values(), key=lambda r: r.created_at, reverse=True)[:limit]

    async def unfinished(self) -> list[InvestigationRecord]:
        return [r for r in self.records.values() if r.status in ("queued", "running")]

    async def mark_running(self, id: uuid.UUID) -> None:
        self._update(id, status="running", started_at=datetime.now(UTC))

    async def mark_succeeded(self, id: uuid.UUID, result: InvestigationResult) -> None:
        self._update(id, status="succeeded", result=result, finished_at=datetime.now(UTC))

    async def mark_failed(self, id: uuid.UUID, error: str) -> None:
        self._update(id, status="failed", error=error, finished_at=datetime.now(UTC))

    async def add_event(self, id: uuid.UUID, event: InvestigationEvent) -> EventRecord:
        record = EventRecord(
            id=next(self._ids), investigation_id=id, event=event, created_at=datetime.now(UTC)
        )
        self.events.append(record)
        return record

    async def events_after(self, id: uuid.UUID, after: int) -> list[EventRecord]:
        return [e for e in self.events if e.investigation_id == id and e.id > after]

    def _update(self, id: uuid.UUID, **changes: object) -> None:
        self.records[id] = self.records[id].model_copy(update=changes)


class ScriptedInvestigation:
    """Emits a short, realistic timeline. Can be held mid-run, made to fail or to hang."""

    def __init__(self, error: Exception | None = None, hang: bool = False) -> None:
        self.error = error
        self.hang = hang
        self.release = asyncio.Event()
        self.release.set()
        self.started: list[uuid.UUID] = []
        # Reported first, as LangGraph does on resume for workers that had finished.
        self.restored: list[Finding] = []

    async def __call__(self, record: InvestigationRecord, on_event: OnEvent) -> InvestigationResult:
        self.started.append(record.id)
        for finding in self.restored:
            await on_event("updates", {"worker": {"findings": [finding]}})
        hypotheses = [Hypothesis(service="payments", description="bad deploy")]
        await on_event("updates", {"planner": {"hypotheses": hypotheses}})
        await self.release.wait()
        await on_event(
            "custom", ToolCallEvent(worker="logs", tool="loki_query", args={"logql": "x"}, ok=True)
        )
        if self.hang:
            await asyncio.Event().wait()
        if self.error:
            raise self.error
        await on_event("updates", {"reporter": {"report": REPORT}})
        return InvestigationResult(
            alert=record.alert,
            fired_at=record.fired_at,
            started_at=datetime.now(UTC),
            report=REPORT,
            hypotheses=hypotheses,
            findings=[],
            evidence_checks=[],
            verdict=None,
            judge_rounds=1,
            usage=[],
            cost_usd=0.05,
            duration_s=1.0,
        )
