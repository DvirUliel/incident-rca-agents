import { useMemo, useState } from 'react'
import { RunView } from '../components/RunView'
import { useClock } from '../hooks/useClock'
import type { AgentId } from '../lib/flow'
import { buildTimeline } from '../lib/timeline'
import { ClockControls } from './ClockControls'
import { countAt, demo, endOf, firstItems } from './data'
import { SETUP_NAMES, realCause, scenarioOf } from './labels'
import { href } from './route'
import type { DemoIndex, DemoRun } from './types'
import { useLoad } from './useLoad'

/** One recorded run in full: every agent's steps, the report and the totals. */
export function DemoRunView({ index, id }: { index: DemoIndex; id: string }) {
  const loaded = useLoad(id, () => demo.run(id))
  if (loaded.error) return <p className="m-auto p-6 text-sm text-bad">{loaded.error}</p>
  if (!loaded.data) return <p className="m-auto p-6 text-sm text-muted">Loading the recording…</p>
  const run = loaded.data
  const scenario = scenarioOf(index, run.scenario)
  return (
    <>
      <p className="flex flex-wrap gap-x-4 gap-y-1 border-b border-line px-6 py-2 text-sm">
        <a
          href={href({ page: 'incident', study: run.study, scenario: run.scenario, attempt: run.attempt })}
          className="text-gold hover:underline"
        >
          Back to the incident
        </a>
        <span className="text-muted">{SETUP_NAMES[run.setup]}</span>
        {scenario && <span className="text-muted">What was injected: {realCause(scenario)}</span>}
        <span className={run.correct ? 'text-ok' : 'text-bad'}>
          {run.correct ? '✓ answered right' : '✗ answered wrong'}
        </span>
      </p>
      <Playback key={run.id} run={run} />
    </>
  )
}

function Playback({ run }: { run: DemoRun }) {
  const clock = useClock(endOf(run.events), true)
  const [picked, setPicked] = useState<AgentId | null>(null)
  const shown = countAt(run.events, clock.t)
  // Rebuilt when a new event comes into view, not on every clock tick.
  const timeline = useMemo(() => buildTimeline(firstItems(run.events, shown)), [run.events, shown])

  return (
    <RunView
      title={run.result.alert}
      timeline={timeline}
      shape={run.setup}
      controls={<ClockControls clock={clock} />}
      grafanaFrom={null}
      result={clock.t >= clock.end ? run.result : null}
      picked={picked}
      onPick={setPicked}
    />
  )
}
