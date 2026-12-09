"""The HTTP API: background runs, statuses, the event stream, limits and restarts."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from investigator.api.app import Services, create_app, services_with
from investigator.config import Settings
from investigator.events import StatusChanged, WorkerFinding
from investigator.graph.state import Finding
from tests.investigator.api.fakes import MemoryStore, ScriptedInvestigation
from tests.investigator.graph.fakes import make_settings

Client = httpx.AsyncClient


class Api:
    def __init__(self, **settings: Any) -> None:
        self.store = MemoryStore()
        self.investigation = ScriptedInvestigation()
        self.settings = make_settings(**settings)

    def services(self) -> Callable[[Settings], AbstractAsyncContextManager[Services]]:
        @asynccontextmanager
        async def open_services(settings: Settings) -> AsyncIterator[Services]:
            yield services_with(self.store, self.investigation, settings)

        return open_services

    @asynccontextmanager
    async def client(self) -> AsyncIterator[Client]:
        app: FastAPI = create_app(self.settings, self.services())
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
                yield client


@pytest.fixture
def api() -> Api:
    return Api()


async def wait_for_status(client: Client, id: str, status: str) -> dict[str, Any]:
    for _ in range(200):
        body: dict[str, Any] = (await client.get(f"/investigations/{id}")).json()
        if body["status"] == status:
            return body
        await asyncio.sleep(0.01)
    raise AssertionError(f"investigation never reached {status}")


def parse_sse(text: str) -> list[dict[str, Any]]:
    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in fields:
            events.append(
                {"id": int(fields["id"]), "type": fields["event"], **json.loads(fields["data"])}
            )
    return events


async def create(client: Client, alert: str = "High 5xx rate on gateway") -> str:
    response = await client.post("/investigations", json={"alert": alert})
    assert response.status_code == 202
    return str(response.json()["id"])


async def test_create_returns_at_once_and_the_run_finishes_in_the_background(api: Api) -> None:
    api.investigation.release.clear()
    async with api.client() as client:
        response = await client.post("/investigations", json={"alert": "  5xx on gateway  "})

        assert response.status_code == 202
        body = response.json()
        assert body["status"] == "queued"
        assert body["alert"] == "5xx on gateway"
        assert response.headers["location"] == f"/investigations/{body['id']}"

        api.investigation.release.set()
        done = await wait_for_status(client, body["id"], "succeeded")

    assert done["root_cause_service"] == "payments"
    assert done["category"] == "code_change"
    assert done["cost_usd"] == 0.05
    assert done["result"]["report"]["suggested_fix"] == "roll back payments to 1.3.2"
    assert done["finished_at"] is not None


async def test_fired_at_defaults_to_now_and_can_be_given(api: Api) -> None:
    fired_at = datetime.now(UTC) - timedelta(minutes=5)
    async with api.client() as client:
        given = await client.post(
            "/investigations", json={"alert": "5xx", "fired_at": fired_at.isoformat()}
        )
        default = await client.post("/investigations", json={"alert": "5xx"})

    assert datetime.fromisoformat(given.json()["fired_at"]) == fired_at
    assert datetime.now(UTC) - datetime.fromisoformat(default.json()["fired_at"]) < timedelta(
        seconds=5
    )


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"alert": "   "},
        {"alert": "x" * 1001},
        {"alert": "5xx", "fired_at": "2026-12-08T10:00:00"},  # no timezone
        {"alert": "5xx", "fired_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()},
        {"alert": "5xx", "fired_at": (datetime.now(UTC) - timedelta(hours=4)).isoformat()},
    ],
)
async def test_invalid_requests_are_rejected(api: Api, body: dict[str, Any]) -> None:
    async with api.client() as client:
        response = await client.post("/investigations", json=body)

    assert response.status_code == 422
    assert api.store.records == {}


async def test_unknown_investigation_is_404(api: Api) -> None:
    async with api.client() as client:
        missing = uuid.uuid4()
        assert (await client.get(f"/investigations/{missing}")).status_code == 404
        assert (await client.get(f"/investigations/{missing}/events")).status_code == 404
        assert (await client.get("/investigations/not-a-uuid")).status_code == 422


async def test_history_is_newest_first_and_limited(api: Api) -> None:
    async with api.client() as client:
        ids = [await create(client, f"alert {i}") for i in range(3)]
        listed = (await client.get("/investigations", params={"limit": 2})).json()
        too_many = await client.get("/investigations", params={"limit": 1000})

    assert [i["id"] for i in listed] == [ids[2], ids[1]]
    assert too_many.status_code == 422


async def test_event_stream_replays_the_whole_timeline_then_ends(api: Api) -> None:
    async with api.client() as client:
        id = await create(client)
        await wait_for_status(client, id, "succeeded")
        response = await client.get(f"/investigations/{id}/events")

    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(response.text)
    assert [e["type"] for e in events] == [
        "status",
        "status",
        "planner.hypotheses",
        "worker.tool_call",
        "report",
        "status",
    ]
    assert [e["status"] for e in events if e["type"] == "status"] == [
        "queued",
        "running",
        "succeeded",
    ]
    assert events[3]["tool"] == "loki_query"
    assert events[4]["report"]["root_cause_service"] == "payments"
    assert [e["id"] for e in events] == sorted(e["id"] for e in events)


async def test_last_event_id_continues_after_that_event(api: Api) -> None:
    async with api.client() as client:
        id = await create(client)
        await wait_for_status(client, id, "succeeded")
        everything = parse_sse((await client.get(f"/investigations/{id}/events")).text)
        rest = parse_sse(
            (
                await client.get(
                    f"/investigations/{id}/events",
                    headers={"Last-Event-ID": str(everything[2]["id"])},
                )
            ).text
        )

    assert rest == everything[3:]


async def test_a_stream_opened_mid_run_gets_live_events(api: Api) -> None:
    api.investigation.release.clear()
    async with api.client() as client:
        id = await create(client)
        await wait_for_status(client, id, "running")
        stream = asyncio.create_task(client.get(f"/investigations/{id}/events"))
        await asyncio.sleep(0.05)  # The stream is now waiting for new events.

        api.investigation.release.set()
        events = parse_sse((await asyncio.wait_for(stream, 5)).text)

    assert [e["type"] for e in events][-3:] == ["worker.tool_call", "report", "status"]
    assert events[-1]["status"] == "succeeded"


async def test_a_crashing_run_is_marked_failed(api: Api) -> None:
    api.investigation.error = RuntimeError("anthropic is down")
    async with api.client() as client:
        id = await create(client)
        failed = await wait_for_status(client, id, "failed")
        events = parse_sse((await client.get(f"/investigations/{id}/events")).text)

    assert failed["error"] == "RuntimeError: anthropic is down"
    assert failed["result"] is None
    assert events[-1] == {
        **events[-1],
        "status": "failed",
        "error": "RuntimeError: anthropic is down",
    }


async def test_a_run_that_takes_too_long_is_stopped() -> None:
    api = Api(investigation_timeout_seconds=0.1)
    api.investigation.hang = True
    async with api.client() as client:
        id = await create(client)
        failed = await wait_for_status(client, id, "failed")

    assert failed["error"] == "timed out after 0.1s"


async def test_only_the_configured_number_of_runs_go_at_once() -> None:
    api = Api(max_concurrent_investigations=1)
    api.investigation.release.clear()
    async with api.client() as client:
        first = await create(client)
        second = await create(client)
        await wait_for_status(client, first, "running")
        await asyncio.sleep(0.05)

        assert (await client.get(f"/investigations/{second}")).json()["status"] == "queued"

        api.investigation.release.set()
        await wait_for_status(client, second, "succeeded")


async def test_runs_left_unfinished_by_a_previous_process_resume_on_startup(api: Api) -> None:
    interrupted = await api.store.create("5xx", datetime.now(UTC))
    await api.store.mark_running(interrupted.id)

    async with api.client() as client:
        await wait_for_status(client, str(interrupted.id), "succeeded")

    assert api.investigation.started == [interrupted.id]


async def test_a_resumed_run_does_not_repeat_saved_findings_in_the_timeline(api: Api) -> None:
    finding = Finding(worker="deploy", status="ok", claim="payments 1.4.0", confidence=0.9)
    interrupted = await api.store.create("5xx", datetime.now(UTC))
    await api.store.mark_running(interrupted.id)
    await api.store.add_event(interrupted.id, StatusChanged(status="running"))
    await api.store.add_event(interrupted.id, WorkerFinding(finding=finding))
    api.investigation.restored = [finding]

    async with api.client() as client:
        await wait_for_status(client, str(interrupted.id), "succeeded")
        events = parse_sse((await client.get(f"/investigations/{interrupted.id}/events")).text)

    assert [e["type"] for e in events].count("worker.finding") == 1


async def test_shutdown_leaves_running_runs_to_resume_later(api: Api) -> None:
    api.investigation.release.clear()
    async with api.client() as client:
        id = await create(client)
        await wait_for_status(client, id, "running")

    assert api.store.records[uuid.UUID(id)].status == "running"
