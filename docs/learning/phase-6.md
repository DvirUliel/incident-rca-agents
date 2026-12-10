# Phase 6: Polish

## What we built
```
investigate(alert)                                    investigator/run.py
  config = trace_config(settings, investigation_id)   investigator/tracing.py
         = {callbacks: [Langfuse CallbackHandler],     ← only if both Langfuse keys are set
            metadata: {langfuse_session_id: id, langfuse_tags: [...]}}
  graph.astream(..., config)  ──► every node / model call / tool fires callbacks
                                    ──► Langfuse client buffers spans, a background thread sends them
  finally: flush_traces()     ──► send what's left, in a thread so the event loop isn't blocked
                                                       ▼
                                          Langfuse Cloud: one trace per investigation
                                          Planner → Logs/Metrics/Deploy (+ tool calls) → Judge → Reporter
```
- **Tracing** (`investigator/tracing.py`, D43): optional Langfuse tracing of every investigation, wired in one place so the CLI, API and evals all get it.
- **Integration tests in CI** (`.github/workflows/ci.yml`, D41): two Postgres service containers, so the store, checkpoint/resume and orders tests run on every pull request.
- **README**: how it works with a diagram, repo map, eval results per scenario, how to run, main decisions, a write-up of a real deployment, and limitations.

Not done, by choice: more scenarios (would cost eval runs) and a public deployment (needs auth, rate limits and a spending cap; written up in the README instead).

## How to run
```bash
# In .env (optional): LANGFUSE_PUBLIC_KEY=..., LANGFUSE_SECRET_KEY=... from a Langfuse Cloud project
uv run uvicorn investigator.api.app:create_app --factory --port 8000
# run an investigation (UI or CLI), then open cloud.langfuse.com → your project → Tracing
```
Without the keys everything works as before and nothing is sent.

## Read the code in this order
1. `investigator/config.py`: the three `langfuse_*` settings
2. `investigator/tracing.py`: client, run config, flush
3. `investigator/run.py`: where `trace_config` and `flush_traces` are called
4. `tests/investigator/test_tracing.py`, and `make_settings` in `tests/investigator/graph/fakes.py` (forces tracing off)
5. `.github/workflows/ci.yml`: the `services:` block
6. `README.md`
7. `docs/learning/decisions.md`: D41 (updated) and D43

## Key concepts

**Callbacks.** LangChain and LangGraph fire events when a chain, node, model call or tool starts, ends or fails. Any object that implements the callback interface can listen. Langfuse's `CallbackHandler` turns those events into a tree of observations. We pass it once in the run config, and LangGraph hands it down to every node and model call inside the graph:
```python
config = {**trace_config(settings, thread_id), "configurable": {"thread_id": thread_id}}
graph.astream(graph_input, config, ...)
```
That's why no agent code changed.

**Traces, spans, sessions.** A *trace* is one request end to end (one investigation). It's made of *spans* (Langfuse calls them observations): one per step, nested by parent. A *generation* is a span for a model call, with tokens and cost. A *session* groups traces; ours is the investigation id, so a run resumed after a crash lands in the same session.

**OpenTelemetry under the hood.** Langfuse v5 is built on OpenTelemetry, the standard for traces. That's what caused the bug we found live: the Anthropic SDK also emits OpenTelemetry spans for each API call, and Langfuse's default filter sends any span with `gen_ai.*` attributes. Those spans had no parent in our investigation, so each Claude call showed up a second time as an empty trace. The fix keeps only spans from Langfuse's own tracer:
```python
Langfuse(..., should_export_span=is_langfuse_span)
```

**Background sending and flush.** The client buffers spans and sends them in batches from a background thread, so tracing doesn't slow the agents. A short-lived process (CLI, eval runner) could exit before the batch is sent, so `investigate()` flushes at the end. `flush()` is blocking network I/O, so it runs in `asyncio.to_thread` and the API's event loop keeps serving other requests.

**Off by default, never fatal.** Tracing turns on only when both keys are set. The test settings set both to `None`, so a shell that exports Langfuse keys still can't make tests send data. A flush error is logged and swallowed, because an outage at Langfuse must not fail an investigation.

**Service containers in CI.** GitHub Actions can start Docker containers next to a job (`services:`), with health checks, and only begins the steps once they're healthy. We used the same image, users and ports as `docker-compose.yml`, so the tests' connection strings work unchanged and CI matches a laptop.

## What the live test found
- The first traced run (bad-deploy-payments, correct, $0.052) reached Langfuse as one `investigation` trace with the full tree.
- It also showed 11 empty `anthropic.messages.create` traces: the duplicate spans described above. The fix hasn't been confirmed on a live run yet; the next run should show one row per investigation.
- Unrelated, but a lesson: switching to a stale `main` before pulling briefly deleted `ui/vite.config.ts`, and the running Vite server restarted without its config (no styles, no API forwarding). Fetch first and move straight to `origin/main`, or restart Vite after switching branches.

## Interview questions

1. **How do you observe what a multi-agent system did?**
   Two layers. Our own event log and `usage` records (tokens and cost per agent) drive the UI and evals. Langfuse tracing shows the inside: the exact prompt each agent got, its answer, each tool call and the latency of each step. I use the first for product features and metrics, the second for debugging a wrong or slow run.

2. **How did you add tracing without touching agent code?**
   LangGraph passes callbacks from the run config down to every node and model call. `investigate()` is the one entry point the CLI, API and evals share, so adding a Langfuse callback there traces everything.

3. **What happens if Langfuse is down or the keys are missing?**
   Missing keys: tracing is off and nothing changes. Langfuse down: spans are sent from a background thread, and the final flush is wrapped so errors are logged, not raised. The investigation still finishes and is saved.

4. **What bug did tracing show, and how did you fix it?**
   Every Claude call appeared twice. The Anthropic SDK emits its own OpenTelemetry span per call, Langfuse's default filter exports any `gen_ai` span, and those spans weren't linked to our trace. I set `should_export_span` to keep only spans from Langfuse's tracer. It shows the value of checking a new integration on a real run, not only in unit tests.

5. **Isn't sending prompts and logs to a third party a problem?**
   For a sandbox, no. In a real company yes: logs can contain customer data. Options are self-hosting Langfuse (it's open source), masking inputs before export (`mask_otel_spans`), or sampling. I chose the cloud tier to avoid running its ClickHouse, Redis and storage locally.

6. **Why run integration tests in CI, and how?**
   The store, checkpoint resume and orders tests catch bugs that fakes can't: SQL, migrations, LangGraph's Postgres checkpointer. CI starts two Postgres service containers that match docker-compose, so the same tests run unchanged. It added about 20 seconds per run.

7. **What's still not tested in CI?**
   Anything that calls Claude (evals run by hand, they cost money), the full sandbox with Loki and Prometheus (tools are tested against recorded responses instead), and an end-to-end browser test.

8. **How would you deploy this?**
   UI as static files on a CDN. API, sandbox and observability on a small VM or container host, with managed Postgres. Before going public: login, per-user rate limits and a daily spending cap on the API key. Deploys from `main` through GitHub Actions, with secrets in GitHub Environments. In a company the sandbox becomes the real Loki, Prometheus and CI/CD history with read-only credentials, and alerts arrive from Alertmanager webhooks.

## Limitations
- The duplicate-span fix hasn't been confirmed on a live run.
- Langfuse's cost figures come from its own price table and can differ slightly from ours, which stays the source of truth.
- Traces include sandbox logs and prompts sent to a third party; no masking.
- A flush after every run adds a short wait at the end of each investigation.
- Still 10 scenarios, tuned on the same set; no held-out test set yet.
- No demo GIF in the README.
