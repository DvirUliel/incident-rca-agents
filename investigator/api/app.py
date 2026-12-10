"""The investigator HTTP API.

Run: uv run uvicorn investigator.api.app:create_app --factory --port 8000
"""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from functools import partial

from fastapi import FastAPI

from investigator.api.openapi import openapi_schema
from investigator.api.routes import router
from investigator.api.runs import Investigate, Notifier, RunManager
from investigator.config import Settings, get_settings
from investigator.db.checkpoints import make_checkpointer
from investigator.db.migrations import migrate
from investigator.db.pool import make_pool
from investigator.db.store import (
    InvestigationRecord,
    InvestigationStore,
    PostgresInvestigationStore,
)
from investigator.run import InvestigationResult, OnEvent, investigate

logger = logging.getLogger("investigator.api")


@dataclass(frozen=True)
class Services:
    store: InvestigationStore
    notifier: Notifier
    runs: RunManager


# Opens everything the routes need and closes it on shutdown. Tests pass in-memory ones.
OpenServices = Callable[[Settings], AbstractAsyncContextManager[Services]]


@asynccontextmanager
async def open_services(settings: Settings) -> AsyncIterator[Services]:
    async with make_pool(settings) as pool:
        async with pool.connection() as conn:
            await migrate(conn)
        checkpointer = make_checkpointer(pool)
        await checkpointer.setup()

        async def run(record: InvestigationRecord, on_event: OnEvent) -> InvestigationResult:
            # The investigation id is the checkpoint thread, so a restart continues the run.
            return await investigate(
                record.alert,
                record.fired_at,
                settings,
                on_event,
                thread_id=str(record.id),
                checkpointer=checkpointer,
            )

        store = PostgresInvestigationStore(pool)
        yield services_with(store, run, settings)


def services_with(
    store: InvestigationStore, investigate: Investigate, settings: Settings
) -> Services:
    notifier = Notifier()
    runs = RunManager(
        store,
        notifier,
        investigate,
        max_concurrent=settings.max_concurrent_investigations,
        timeout_s=settings.investigation_timeout_seconds,
    )
    return Services(store=store, notifier=notifier, runs=runs)


def create_app(settings: Settings | None = None, services: OpenServices = open_services) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level)
    # One line per backend or Anthropic request is noise (httpx2 is what the SDK uses).
    for noisy in ("httpx", "httpx2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with services(settings) as opened:
            app.state.services = opened
            resumed = await opened.runs.resume_unfinished()
            logger.info("api ready", extra={"resumed_investigations": resumed})
            try:
                yield
            finally:
                await opened.runs.shutdown()

    app = FastAPI(title="Incident RCA investigator", version="0.1.0", lifespan=lifespan)
    app.include_router(router)
    app.openapi = partial(openapi_schema, app)  # type: ignore[method-assign]
    return app
