# Phase 5: UI

## What we built
```
Browser :5173 (Vite)
  ├─ /lab/*  ──proxy──► lab API :8090 (evals/lab.py) ──► chaos control ──► sandbox
  └─ /api/*  ──proxy──► investigator API :8000
                          POST /investigations            ◄── "Investigate"
                          GET  /investigations/{id}/events ◄── EventSource (live timeline)
                          GET  /investigations/{id}        ◄── report + totals when finished
                          GET  /investigations             ◄── history
```
- **Lab API** (`evals/lab.py`): list scenarios, inject one, reset, status. Separate from the investigator so it can never reach fault injection or answers (D39).
- **UI** (`ui/`): React + TypeScript + Vite + Tailwind. Left: lab controls, alert, history. Center: planner, one lane per worker, Judge rounds. Right: the report with evidence that links to Grafana and shows whether the Judge verified it. Footer: tokens, model calls, Judge rounds, cost, duration.
- **Typed contract** (`investigator/api/openapi.py`, `ui/src/api/*.gen.ts`): TypeScript types generated from the FastAPI schemas, including the SSE event types (D40).
- **CI** (`.github/workflows/ci.yml`): Python and UI checks on every pull request (D41).

## How to run
```bash
docker compose up -d --build --wait
uv run uvicorn investigator.api.app:create_app --factory --port 8000   # terminal 1
uv run uvicorn evals.lab:create_lab --factory --port 8090              # terminal 2
cd ui && npm install && npm run dev                                    # terminal 3
# open http://localhost:5173
```
Demo: pick a scenario, Inject, wait for the countdown (symptoms need time to show in metrics), Investigate, watch the lanes fill, read the report, then Reset.

## Read the code in this order
1. `evals/lab.py`: the lab API and its lock
2. `investigator/api/openapi.py`: adding the event types to the schema
3. `ui/vite.config.ts`: the proxy and test setup
4. `ui/src/api/types.ts`, `client.ts`: generated types and the fetch wrapper
5. `ui/src/hooks/useInvestigationEvents.ts`: the SSE hook
6. `ui/src/lib/timeline.ts`: events → lanes, Judge rounds, report; then `ui/src/lib/flow.ts`: timeline → agent and arrow states for the diagram
7. `ui/src/App.tsx` → `components/InvestigationView.tsx` → `FlowGraph.tsx`, `AgentDetail.tsx`, `ReportPanel.tsx`, `RunFooter.tsx`, then `LabPanel.tsx`, `AlertForm.tsx`, `History.tsx`; `hooks/useReplay.ts` for replay
8. Tests: `ui/src/**/*.test.ts(x)`, `ui/src/test/` (fixtures, fake EventSource), `tests/evals/test_lab.py`, `tests/investigator/api/test_openapi.py`
9. `.github/workflows/ci.yml`, then `docs/learning/decisions.md` D39-D41

## Key concepts

**EventSource.** The browser's built-in SSE client. `new EventSource(url)`, then `addEventListener("worker.finding", ...)` per event type (the server's `event:` field). It reconnects by itself and sends `Last-Event-ID`. It also reconnects when the server ends the stream normally, so the hook closes it on the final status.

**Effects with cleanup.** `useEffect(() => { open; return () => close }, [id])`. React runs the cleanup when the id changes or the component unmounts, so a stream is never left open. In development `StrictMode` mounts twice on purpose to catch missing cleanups.

**`key` resets state.** `<InvestigationView key={id} />`: a new key is a new component, so the event list starts empty without any "reset" code.

**Reducer for the event list.** Events only append, and ids only grow, so the reducer skips an id it has already seen. It's a cheap guard against duplicates.

**A pure function for the view.** `buildTimeline(events)` has no React in it. That makes the grouping logic trivial to test, and the component just renders the result.

**Animation derived from data.** The diagram stores no animation state. `buildFlow(timeline)` says which agent is active and which arrows carry work (`flowing`, or `returning` when the Judge sends a worker back), and the components draw that: SVG `<animateMotion>` moves dots along the arrow's path, a CSS keyframe makes the active agent glow. Replay just feeds the same events in slowly, so it animates exactly like the live run.

**Dev proxy instead of CORS.** The browser only talks to :5173; Vite forwards `/api` and `/lab`. Same-origin, so no CORS settings on either API.

**Generated types.** `schemas.py` is the source of truth. `npm run gen:api` turns the OpenAPI schema into TypeScript, and CI fails if they're out of date, so a renamed field breaks the build instead of the demo.

**Testing UI without a backend.** `fetch` is replaced with a small router of fake responses, and `EventSource` with a fake that tests drive with `emit()`. Tests find elements by role and label, as a user would.

## Interview questions

1. **How does the UI show progress live?**
   It opens an `EventSource` to the events endpoint. Each event (plan, tool call, finding, verdict, report) is appended to a list, and a pure function groups it into worker lanes and Judge rounds. If the connection drops, the browser reconnects with `Last-Event-ID` and the server continues from there.

2. **Why is fault injection a separate API?**
   The investigator must never be able to reach the answers. Keeping injection in a separate lab app means there's no code path from the investigator to it, and a test checks the investigator never imports `evals` or the chaos code. The lab also never sends ground truth to the browser.

3. **How do you keep frontend and backend types in sync?**
   The TypeScript types are generated from FastAPI's OpenAPI schema, which comes from the Pydantic models. CI regenerates them and fails on any difference. I had to add the SSE event types to the schema myself, because OpenAPI only describes the stream's frame.

4. **What did you have to handle around EventSource?**
   Closing it on the final status (otherwise it reconnects forever), closing it on unmount (effect cleanup), skipping duplicate ids, showing a "reconnecting" state, and starting fresh when the user picks another investigation (`key`).

5. **Why no Redux or React Query?**
   One page, three requests and one stream. Local state and two small hooks are enough and easier to explain. React Query would help with caching and refetching if the app grew more screens.

6. **How is the UI tested?**
   Unit tests for the timeline logic, hook tests with a fake `EventSource`, a component test for the report, and one whole-page test that walks the demo: choose a scenario, inject, investigate, stream events, see the report. All without a backend.

7. **How would you deploy this?**
   `vite build` produces static files for a CDN (Vercel). The API URL would come from config instead of the dev proxy, so the API would need CORS for the UI's domain, plus authentication and rate limits. The lab API would not be deployed publicly at all (planned for Phase 6).

8. **How does the UI animate the agents, and how did you keep it testable?**
   A pure function turns the events into each agent's state (idle, active, done, failed) and each arrow's state (idle, flowing, returning, done). The components only draw it: SVG dots move along active arrows, the active agent glows. So the logic is unit-tested without rendering, and a replay of saved events animates the same way as a live run. Animations stop when the OS asks for reduced motion.

## Live runs (by hand, real API)
| Scenario | Root cause found | Judge | Cost | Time |
|---|---|---|---|---|
| bad-deploy-payments | payments, code_change | round 1, 15/17 verified | $0.059 | 34s |
| slow-provider-with-harmless-deploy | payments, dependency_latency (ignored the decoy gateway deploy) | round 1 | $0.060 | 36s |
| postgres-down | postgres, infrastructure | round 1, 11/11 verified | $0.067 | 41s |
| gateway-timeout-config | gateway, config_change | round 1, 14/15 verified | $0.068 | 40s |

All four were right. None needed a second Judge round, although 13/30 eval runs on Dec 7 did (same models, settings and Judge code). With 4 runs that can be chance (about 1 in 10); it could also mean the Judge now accepts more readily. Not investigated further to save cost; the loop itself is covered by graph tests (`test_follow_up_runs_only_the_requested_worker_then_reports`, `test_judge_loop_stops_at_the_cap`) and by the UI flow tests.

Twice the Deploy worker's quotes were rejected because it rebuilt a JSON record from memory and skipped a line of a diff. The check was right; the worker prompt should ask for one unbroken quote (planned, needs an eval).

## Limitations
- No end-to-end browser test (Playwright) against the real stack; the whole-page test uses fakes.
- The Judge's send-back loop hasn't been seen in the UI with a real run (see Live runs); the next eval run should re-measure how often it happens.
- The history list refreshes on actions, not live; another tab's new investigation appears on the next refresh.
- The lab API has no auth and can stop containers: localhost only.
- The diagram's positions are fixed; a seventh agent means new coordinates. Narrow screens scroll it sideways.
- No formatter in the UI yet (Python has ruff format).
