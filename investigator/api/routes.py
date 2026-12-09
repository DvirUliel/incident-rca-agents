import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.sse import EventSourceResponse, ServerSentEvent

from investigator.api.runs import Notifier, RunManager
from investigator.api.schemas import CreateInvestigation, InvestigationDetail, InvestigationSummary
from investigator.db.store import InvestigationRecord, InvestigationStore
from investigator.events import FINISHED, StatusChanged

router = APIRouter()

# A safety net only: streams normally wake up as soon as an event is saved.
STREAM_POLL_S = 15.0


def get_store(request: Request) -> InvestigationStore:
    store: InvestigationStore = request.app.state.services.store
    return store


def get_runs(request: Request) -> RunManager:
    runs: RunManager = request.app.state.services.runs
    return runs


def get_notifier(request: Request) -> Notifier:
    notifier: Notifier = request.app.state.services.notifier
    return notifier


Store = Annotated[InvestigationStore, Depends(get_store)]


async def existing(id: uuid.UUID, store: Store) -> InvestigationRecord:
    # A dependency, so a stream for an unknown id is a 404 before any event is sent.
    record = await store.get(id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "investigation not found")
    return record


Existing = Annotated[InvestigationRecord, Depends(existing)]


@router.post(
    "/investigations", status_code=status.HTTP_202_ACCEPTED, response_model=InvestigationSummary
)
async def create_investigation(
    body: CreateInvestigation,
    response: Response,
    store: Store,
    runs: Annotated[RunManager, Depends(get_runs)],
) -> InvestigationSummary:
    record = await store.create(body.alert, body.fired_at or datetime.now(UTC))
    await runs.emit(record.id, StatusChanged(status="queued"))
    runs.start(record)
    response.headers["Location"] = f"/investigations/{record.id}"
    return InvestigationSummary.of(record)


@router.get("/investigations", response_model=list[InvestigationSummary])
async def list_investigations(
    store: Store, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[InvestigationSummary]:
    return [InvestigationSummary.of(r) for r in await store.recent(limit)]


@router.get("/investigations/{id}", response_model=InvestigationDetail)
async def get_investigation(record: Existing) -> InvestigationDetail:
    return InvestigationDetail.of(record)


@router.get("/investigations/{id}/events", response_class=EventSourceResponse)
async def stream_events(
    record: Existing,
    store: Store,
    notifier: Annotated[Notifier, Depends(get_notifier)],
    last_event_id: Annotated[int | None, Header()] = None,
) -> AsyncIterator[ServerSentEvent]:
    """The timeline so far, then live events until the investigation finishes.

    Browsers reconnect by themselves and send Last-Event-ID, so nothing is sent twice.
    """
    after = last_event_id or 0
    while True:
        changed = notifier.watch(record.id)  # Before reading, so no event slips between.
        for saved in await store.events_after(record.id, after):
            yield ServerSentEvent(
                id=str(saved.id), event=saved.event.type, data=saved.event.model_dump(mode="json")
            )
            after = saved.id
            if isinstance(saved.event, StatusChanged) and saved.event.status in FINISHED:
                return
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(changed.wait(), STREAM_POLL_S)


@router.get("/healthz", include_in_schema=False)
async def healthz() -> dict[str, str]:
    return {"status": "ok"}
