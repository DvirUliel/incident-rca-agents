# Phase 4: API

## What we built
```
POST /investigations ──► insert row (queued) ──► RunManager.start() ──► 202 + Location     (~10ms)
                                                   │
                         asyncio.Task, max 2 at once, 600s timeout
                                                   │
                         investigate(thread_id=id, checkpointer=Postgres)
                          │ every stream chunk ─► typed event ─► investigation_events ─► Notifier
                          │ every superstep ───► LangGraph checkpoint
                          ▼
                         succeeded (result JSON) | failed (error)

GET /investigations/{id}/events ──► saved events after Last-Event-ID, then wait for the Notifier, repeat
                                     ends after the final status event
```
- **Background jobs** (`investigator/api/runs.py`): `RunManager` starts, limits, times out and records runs; on startup it resumes runs a previous process left unfinished.
- **Live progress** (`investigator/api/routes.py`, `investigator/events.py`): typed events saved in Postgres and streamed as SSE, with replay and reconnection.
- **Crash recovery** (`investigator/run.py`, `investigator/db/checkpoints.py`): LangGraph's Postgres checkpointer; `investigate()` starts or continues a run.
- **Storage** (`investigator/db/`): migrations, a store behind a small Protocol, its own `rca-db` container.

## How to run
```bash
docker compose up -d --build --wait            # includes rca-db on :55433
uv run uvicorn investigator.api.app:create_app --factory --port 8000
# open http://localhost:8000/docs for the interactive API

curl -i -X POST localhost:8000/investigations -H 'content-type: application/json' \
  -d '{"alert": "High 5xx error rate on gateway POST /checkout"}'
curl -N localhost:8000/investigations/<id>/events      # live timeline
curl localhost:8000/investigations/<id>                # status + full result
curl localhost:8000/investigations?limit=10            # history
```

## Read the code in this order
1. `investigator/events.py`: the event types and `from_stream` (LangGraph chunks → events)
2. `investigator/run.py`: `investigate()` as "start, continue or return"
3. `investigator/db/migrations/001_investigations.sql`, `migrations.py`, `pool.py`, `checkpoints.py`
4. `investigator/db/store.py`: the `InvestigationStore` Protocol and the Postgres version
5. `investigator/api/runs.py`: `Notifier` and `RunManager`
6. `investigator/api/schemas.py`, `routes.py`, `app.py` (lifespan: open, migrate, resume, shut down)
7. Tests: `tests/investigator/api/test_api.py` (with `fakes.py`), `test_store.py`, `test_resume.py`, `test_checkpoints.py`
8. `docs/learning/decisions.md` D35-D38

## Key concepts

**202 Accepted + a background task.** Long work shouldn't hold an HTTP request open. Save the job, start it, return its id and a `Location` header; the client follows progress elsewhere. That's the same pattern a job queue gives, here with `asyncio.create_task` because the work is I/O-bound and runs in one process.

**Semaphore = a concurrency limit.** `asyncio.Semaphore(2)` lets two runs hold a slot; a third waits (status `queued`) until one finishes. It protects the API budget and the backends from a burst of alerts.

**`asyncio.timeout` and who raised the TimeoutError.** A `TimeoutError` can come from our deadline or from deep inside the run. `deadline.expired()` tells them apart, so only ours is reported as "timed out".

**Cancellation is not failure.** On shutdown, tasks are cancelled and stay `running` in the database, so the next start resumes them. `except Exception` doesn't catch `CancelledError` (it's a `BaseException`), which is exactly what we want.

**SSE.** One long HTTP response of `id:` / `event:` / `data:` blocks. The browser's `EventSource` reconnects by itself and sends `Last-Event-ID`. Because events are saved with increasing ids, "send everything after N" is one SQL query.

**Watch before you read.** The stream takes the notifier's `asyncio.Event` *before* it reads saved events. If it read first, an event saved between the read and the wait would be missed until the 15s fallback.

**Checkpoints and supersteps.** LangGraph saves the state after each superstep (all nodes that run together). Parallel workers that finished inside an interrupted superstep are saved as pending writes, so a resume runs only the unfinished ones. `durability="sync"` makes sure a step is saved before the next begins.

**Deserialization is a security boundary.** Turning stored bytes back into arbitrary classes can execute code if someone can write to the database. The checkpointer gets an explicit allowlist of our state classes.

**A Protocol for the store.** `InvestigationStore` is a `typing.Protocol` (structural typing, no base class). The Postgres store and the test's in-memory store both satisfy it, so the API tests run in milliseconds without a database, and `test_store.py` tests the real one against Postgres.

## What the live test found
We ran one real investigation (bad payments deploy), `kill -9`'d the server after two of three workers had finished, restarted it and reconnected with `Last-Event-ID`:
- It resumed and finished correctly: payments, code_change, confidence 0.88, one planner call, $0.059.
- The reconnecting stream continued at the right event with no gap.
- **Bug found:** LangGraph reports restored findings again on resume, so the timeline showed two findings twice (the state was fine). Fixed by skipping node outputs the timeline already has; there's a unit test for it and the resume test documents LangGraph's behaviour.
- **Config bug found:** the local `.env` still pointed `DATABASE_URL` at the sandbox Postgres, so the first run used the wrong database. `.env` overrides code defaults; a changed default needs `.env` updated too.

## Interview questions

1. **Why does POST return 202 and not the result?**
   An investigation takes about a minute. Holding the request open hits proxy timeouts, dies if the client leaves, and can't show progress. The API saves the job, starts it in the background and returns its id; progress comes over SSE and the result from `GET /investigations/{id}`.

2. **Why asyncio tasks and not Celery?**
   The work is I/O-bound and runs a few at a time in one process, so asyncio is enough and there's no broker to run. The cost is that jobs share the API's process: a crash stops them (checkpoints resume them) and several replicas would need a shared queue or a claim column. That's when I'd move to a real queue.

3. **How does the live stream work, and what if the connection drops?**
   Every event is saved in Postgres with an increasing id before it's announced. The SSE endpoint sends saved events after the client's position, then waits for a notification. Browsers reconnect automatically with `Last-Event-ID`, and the server continues after that id, so nothing is lost or repeated.

4. **Why SSE and not WebSockets?**
   Data only flows from the server. SSE is plain HTTP, works through proxies, and has reconnection built into the browser. WebSockets are for two-way traffic and need reconnection and replay written by hand.

5. **What happens if the server crashes in the middle of an investigation?**
   The graph state is checkpointed to Postgres after every step, keyed by the investigation id. On startup the API finds runs still marked `running` and continues them from the last checkpoint. Workers that had already finished aren't run again. I tested it with a real `kill -9`.

6. **What did the crash test teach you?**
   That LangGraph re-reports restored results on resume. The state was correct, but our timeline showed duplicates. Unit tests with fakes wouldn't have shown it; a real crash did. I fixed it, added a test, and wrote down the remaining gap: a worker interrupted mid-loop restarts its loop.

7. **How do you limit cost and load?**
   A semaphore caps concurrent runs (default 2), each run has a hard timeout, workers have tool-call limits, and the Judge loop has a cap. Every run records its token usage and cost.

8. **Is it safe to restore checkpoints?**
   Only for known classes. Deserializing arbitrary classes from stored data can lead to code execution if an attacker can write to the database, so the checkpointer has an allowlist of the state's own classes; anything else comes back as plain data.

9. **How would you scale this to several API replicas?**
   Three changes: a way for one replica to claim a job (a job queue, or `SELECT ... FOR UPDATE SKIP LOCKED`), Postgres `LISTEN/NOTIFY` instead of the in-process notifier, and resume-on-startup limited to jobs nobody else holds. The event log and checkpoints already live in Postgres, so they work across replicas as they are.

## Limitations
- One process: the notifier and the jobs are in-process (D35, D36).
- A worker interrupted mid-loop starts its loop again, so some tool calls (and their cost) repeat after a crash.
- No authentication or rate limiting: this API is meant for a local demo. In production it would sit behind auth, and `POST` would be rate limited per user.
- No cancel endpoint: a running investigation can only be stopped by its timeout.
