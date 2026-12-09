"""Runs investigations as background tasks inside the API process."""

import asyncio
import logging
import uuid
import weakref
from collections.abc import Awaitable, Callable

from investigator.db.store import InvestigationRecord, InvestigationStore
from investigator.events import (
    InvestigationEvent,
    JudgeVerdict,
    PlannerDone,
    ReportWritten,
    StatusChanged,
    WorkerFinding,
    from_stream,
)
from investigator.run import InvestigationResult, OnEvent

logger = logging.getLogger("investigator.runs")

# Runs one investigation (starting it, or continuing it from its checkpoint).
Investigate = Callable[[InvestigationRecord, OnEvent], Awaitable[InvestigationResult]]

# Node outputs. On resume LangGraph reports the saved outputs of finished nodes again.
_NODE_OUTPUTS = (PlannerDone, WorkerFinding, JudgeVerdict, ReportWritten)


class Notifier:
    """Wakes up the event streams of an investigation when it gets a new event.

    A stream calls watch() *before* reading the saved events, then waits on what it got.
    An event saved after the read sets that same asyncio.Event, so no wake-up is missed.
    In-process only: with several API replicas this would become Postgres LISTEN/NOTIFY.
    """

    def __init__(self) -> None:
        # Weak values: the entry disappears once no stream is waiting on it.
        self._waiting: weakref.WeakValueDictionary[uuid.UUID, asyncio.Event] = (
            weakref.WeakValueDictionary()
        )

    def watch(self, id: uuid.UUID) -> asyncio.Event:
        event = self._waiting.get(id)
        if event is None:
            event = self._waiting[id] = asyncio.Event()
        return event

    def notify(self, id: uuid.UUID) -> None:
        event = self._waiting.pop(id, None)
        if event is not None:
            event.set()


class RunManager:
    def __init__(
        self,
        store: InvestigationStore,
        notifier: Notifier,
        investigate: Investigate,
        max_concurrent: int,
        timeout_s: float,
    ) -> None:
        self._store = store
        self._notifier = notifier
        self._investigate = investigate
        self._slots = asyncio.Semaphore(max_concurrent)
        self._timeout_s = timeout_s
        self._tasks: dict[uuid.UUID, asyncio.Task[None]] = {}

    def start(self, record: InvestigationRecord) -> None:
        task = asyncio.create_task(self._run(record), name=f"investigation-{record.id}")
        self._tasks[record.id] = task
        task.add_done_callback(lambda t: self._finished(record.id, t))

    async def resume_unfinished(self) -> int:
        """Restart runs that a previous process left queued or running."""
        records = await self._store.unfinished()
        for record in records:
            logger.info("resuming investigation", extra={"investigation_id": str(record.id)})
            self.start(record)
        return len(records)

    async def shutdown(self) -> None:
        # Cancelled runs stay "running" in the database and resume on the next start.
        for task in self._tasks.values():
            task.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    async def emit(self, id: uuid.UUID, event: InvestigationEvent) -> None:
        await self._store.add_event(id, event)
        self._notifier.notify(id)

    async def _run(self, record: InvestigationRecord) -> None:
        async with self._slots:
            await self._store.mark_running(record.id)
            await self.emit(record.id, StatusChanged(status="running"))

            already_saved = await self._saved_node_outputs(record.id)

            async def on_event(mode: str, chunk: object) -> None:
                for event in from_stream(mode, chunk):
                    if event.model_dump_json() not in already_saved:
                        await self.emit(record.id, event)

            try:
                async with asyncio.timeout(self._timeout_s) as deadline:
                    result = await self._investigate(record, on_event)
            except Exception as exc:  # Not CancelledError: a cancelled run resumes later.
                await self._fail(record.id, self._error_text(exc, deadline.expired()))
            else:
                await self._store.mark_succeeded(record.id, result)
                await self.emit(record.id, StatusChanged(status="succeeded"))

    async def _saved_node_outputs(self, id: uuid.UUID) -> set[str]:
        """What a previous process already recorded, so a resumed run doesn't repeat it."""
        saved = await self._store.events_after(id, after=0)
        return {e.event.model_dump_json() for e in saved if isinstance(e.event, _NODE_OUTPUTS)}

    def _error_text(self, exc: Exception, timed_out: bool) -> str:
        if isinstance(exc, TimeoutError) and timed_out:
            return f"timed out after {self._timeout_s:g}s"
        logger.exception("investigation failed", exc_info=exc)
        return f"{type(exc).__name__}: {exc}"

    async def _fail(self, id: uuid.UUID, error: str) -> None:
        await self._store.mark_failed(id, error)
        await self.emit(id, StatusChanged(status="failed", error=error))

    def _finished(self, id: uuid.UUID, task: asyncio.Task[None]) -> None:
        self._tasks.pop(id, None)
        if not task.cancelled() and (exc := task.exception()) is not None:
            # Only reached if even recording the failure failed (e.g. the database is down).
            logger.error(
                "investigation task crashed",
                exc_info=exc,
                extra={"investigation_id": str(id)},
            )
