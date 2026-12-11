# Phase 8: Public replay demo

## What we built
A static website that replays real recorded investigations and shows the studies' results. Live at https://incident-rca-agents.pages.dev. It costs $0, has no server, calls no model and holds no API key.

```
evals/results/*.json ──► evals/demo.py ──► ui/public/demo/        (committed)
  (Studies 1–3)           export + credential check   index.json
                                                      runs/<id>.json  × 53
                                    │
                    npm run build:demo (vite --mode demo)
                                    ▼
                              ui/dist  ──► Cloudflare Pages (from the `production` branch)
                                    │
             browser: fetch JSON ──► replay clock ──► the same RunView/FlowGraph as the live UI
```

- **Export** (`evals/demo.py`): reads the three studies' result files and writes one index (scores, scenarios with their answers, a list of runs) and one file per replayable run. Only Studies 2 and 3 recorded timelines, so 53 runs replay and Study 1 shows as scores.
- **Credential guard:** every file is checked before any is written, for Anthropic and Langfuse key formats and for the actual key values in `.env`. One match and nothing is written.
- **A recording bug:** the single agent's finding was never recorded as an event. Fixed in `investigator/events.py`; the export patches the old recordings from the saved result.
- **One display, two data sources:** `RunView` draws a run. `InvestigationView` feeds it live SSE events; `DemoRunView` feeds it recorded events through a replay clock.
- **Three graph shapes:** the diagram draws the full team, the team without a Judge, or the single agent, so each recording shows the graph that really ran.
- **Pages:** Overview (what the system is, the study in three numbers, one button into the decisive incident), Incidents (every replayable incident; one incident replays every setup side by side on one clock), Results (findings, scores, how the comparison was kept fair). Each fits one desktop screen.
- **Releases:** `main` is development; Cloudflare deploys `production`. A release is a merge from `main` into `production`.

## How to run
```bash
uv run python -m evals.demo                 # re-export the recorded runs (only after a new study)
cd ui && npm run dev:demo                   # the demo at http://localhost:5173
npm run build:demo                          # what Cloudflare serves, in ui/dist
```
Cloudflare Pages settings: build command `cd ui && npm ci && npm run build:demo`, output directory `ui/dist`, production branch `production`.

## Read the code in this order
1. `evals/demo.py`: the models, `demo_run`, `with_single_agent_finding`, `export` and `check_no_credentials`
2. `tests/evals/test_demo.py`: what gets published, and that credentials never do
3. `investigator/events.py`: the one-line recording fix (`"single_agent"` next to `"worker"`)
4. `ui/src/Root.tsx`: picks the demo or the live app at build time
5. `ui/src/demo/data.ts` and `useLoad.ts`: loading the JSON, cached
6. `ui/src/hooks/useClock.ts` and its test: the replay clock
7. `ui/src/demo/Compare.tsx`: several runs on one clock
8. `ui/src/components/RunView.tsx`, `ui/src/lib/flow.ts` (`buildFlow(timeline, shape)`) and `FlowGraph.tsx` (`LAYOUTS`)
9. `ui/src/demo/route.ts`, `DemoApp.tsx`, `Overview.tsx`, `Incident.tsx`, `DemoRunView.tsx`: the pages
10. `docs/learning/decisions.md`: D50

## Key concepts

**Static site instead of a backend.** The recorded data never changes, so a server would only add cost, cold starts and attack surface. The browser fetches plain JSON files from a CDN. Example: `demo.run(id)` is essentially `fetch(`${BASE}/runs/${id}.json`)`.

**Build modes.** `vite --mode demo` sets `import.meta.env.MODE` to `'demo'` at build time. `Root.tsx` uses it in a lazy import, so the bundler drops the live app, and the public bundle contains no code that calls `/api` or `/lab`. We checked the built files for those paths.

**Container and presentational components.** `RunView` only draws: it takes a timeline and shows the diagram, the agent's details and the report. Who builds the timeline is someone else's job: the live page from SSE, the demo from a recording. One component, two sources, no duplicated UI.

**A replay clock.** Recordings store each event's time since the start (`at_s`). The clock measures real time with `performance.now()` (timers drift, and slow down in background tabs) and shows every event whose `at_s` is at or before the current position. The position lives in a ref, because the timer and the scrubber both move it; with plain state, a tick right after a seek would undo the seek.

**Pairing.** In Studies 2 and 3 every setup investigated the same injected incident at the same moment. Runs with the same study, scenario and attempt are a pair, so the demo can play them side by side on one clock: the comparison you see is the one we measured.

**Hash routing.** Routes live after `#` (`#/incident/study3/postgres-down/1`). The browser never sends the hash to the server, so a static host needs no rewrite rules, and links can still be shared.

**Fail closed.** The export checks everything first and writes only if all of it passes. A failed check leaves no half-written folder that might get committed.

## Interview questions

1. **Why a static site and not your API on a free tier?**
   The data is fixed, so a server adds nothing. Free backends sleep and take 30 seconds or more to wake, and a public server is one more thing to secure. A static site is free, fast, can't be attacked through an API, and can't leak a key because there is none.

2. **How do you know no API key ends up on the site?**
   Three layers. Nothing in the demo calls a model, so it never needs a key. The export checks every file for key formats and for the real key values from `.env` before writing anything, and a test proves it writes nothing when one matches. And the demo build leaves out all API code, which we checked in the built files.

3. **Is the replay honest? Could you have edited it?**
   It plays the events recorded during the eval runs, at their recorded times. The export changes three things, all documented: it adds a start and an end status event, and for old single-agent runs it adds the finding from the saved result, because a bug meant it wasn't recorded as an event. That finding's exact time wasn't recorded, so it's placed just before the report.

4. **What was the recording bug, and why did nobody notice?**
   The event stream only turned the `worker` node's output into finding events. The single agent is a different node, so its finding was dropped. The live UI never runs the single agent, and scoring reads findings from the final result, not the events, so nothing visible broke until the demo tried to replay it.

5. **How does the replay stay in step across several runs?**
   One clock drives all of them. Each run shows the events up to the clock's position, so at any moment you see what each setup had done after the same number of seconds.

6. **Why hash routing and not React Router?**
   Five routes, and the hash works on any static host without rewrite rules. A router library would be a dependency for very little. In a bigger app with nested layouts or data loading, a router would earn its place.

7. **How do you release it?**
   `main` is where development happens, with CI on every pull request. Cloudflare Pages builds and deploys the `production` branch. A release is a merge from `main` into `production`, so a half-finished change on `main` never goes public.

8. **What would you do differently with more time?**
   Record Study 1's timelines (they weren't saved then), check the layout on phones, and add a small end-to-end test that loads the built site and plays one incident.

## Limitations
- The demo only replays. It can't run a new investigation; that needs the local stack and an API key.
- Only Studies 2 and 3 can be replayed; Study 1 is scores only.
- The exported files (about 1.5 MB) are committed and must be re-exported by hand after a new study.
- The single agent's finding in old recordings appears at the report's time, not when it really happened.
- Phone and narrow layouts work (the pages stack and scroll) but were not checked carefully.
- The scenarios' answers are public in the demo. That's fine for people, but they must never be given to an agent.
