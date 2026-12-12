import { useMemo, type ReactNode } from 'react'
import { FlowGraph } from '../components/FlowGraph'
import { useClock, type Clock, type ClockSpeed } from '../hooks/useClock'
import { buildFlow } from '../lib/flow'
import { percent, seconds, usd } from '../lib/format'
import { buildTimeline } from '../lib/timeline'
import { ClockControls } from './ClockControls'
import { countAt, demo, endOf, firstItems } from './data'
import { CATEGORY_NAMES, SETUP_DESCRIPTIONS, SETUP_NAMES } from './labels'
import { href } from './route'
import type { DemoRun, DemoRunSummary } from './types'
import { useLoad } from './useLoad'

type Props = {
  runs: DemoRunSummary[]
  // Shown left of the playback controls, in the same row.
  title?: ReactNode
  autoplay?: boolean
  speed?: ClockSpeed
}

/**
 * Every setup's run of one incident, replayed on one clock so they stay in step. It fills the
 * height its parent gives it; the answer cards take what's left, so nothing moves as it plays.
 */
export function Compare({ runs, title, autoplay = false, speed }: Props) {
  const ids = runs.map((r) => r.id)
  const loaded = useLoad(ids.join(','), () => Promise.all(ids.map((id) => demo.run(id))))
  if (loaded.error) return <p className="p-6 text-sm text-bad">{loaded.error}</p>
  if (!loaded.data) return <p className="p-6 text-sm text-muted">Loading the recordings…</p>
  return <Playback runs={loaded.data} title={title} autoplay={autoplay} speed={speed} />
}

type PlaybackProps = { runs: DemoRun[]; title: ReactNode; autoplay: boolean; speed?: ClockSpeed }

function Playback({ runs, title, autoplay, speed }: PlaybackProps) {
  const clock = useClock(Math.max(...runs.map((r) => endOf(r.events))), autoplay, speed)
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center justify-between gap-6 border-b border-line px-5 py-3 max-lg:flex-wrap">
        <div className="min-w-0 flex-1">{title}</div>
        <div className="max-lg:w-full lg:shrink-0">
          <ClockControls clock={clock} />
        </div>
      </div>
      <div
        className={`grid min-h-0 flex-1 grid-cols-1 divide-line max-lg:divide-y lg:divide-x ${runs.length === 3 ? 'lg:grid-cols-3' : 'lg:grid-cols-2'}`}
      >
        {runs.map((run) => (
          <Lane key={run.id} run={run} clock={clock} />
        ))}
      </div>
    </div>
  )
}

function Lane({ run, clock }: { run: DemoRun; clock: Clock }) {
  const shown = countAt(run.events, clock.t)
  const timeline = useMemo(() => buildTimeline(firstItems(run.events, shown)), [run.events, shown])
  const flow = useMemo(() => buildFlow(timeline, run.setup), [timeline, run.setup])
  const calls = Object.values(timeline.lanes).reduce(
    (n, lane) => n + lane.filter((item) => item.kind === 'tool_call').length,
    0,
  )
  const report = timeline.report
  const ended = clock.t >= endOf(run.events)

  return (
    <section aria-label={SETUP_NAMES[run.setup]} className="flex min-h-0 min-w-0 flex-col gap-2 px-5 py-3">
      <header>
        <h3 className="font-display text-xl text-ink">{SETUP_NAMES[run.setup]}</h3>
        <p className="text-xs text-muted lg:truncate">{SETUP_DESCRIPTIONS[run.setup]}</p>
      </header>
      {/* Sized from the window's height, so on a short screen the diagram shrinks instead of
          pushing the answer off it. */}
      <div className="mx-auto w-full max-w-[min(30rem,calc(19vh*2.5))]">
        <FlowGraph flow={flow} timeline={timeline} compact />
      </div>
      <p className="font-mono text-xs tabular-nums text-muted">
        {calls} tool calls
        {timeline.judgeRounds.length > 0 &&
          `, ${timeline.judgeRounds.length} Judge ${timeline.judgeRounds.length === 1 ? 'round' : 'rounds'}`}
        {ended && `, ${seconds(run.duration_s)}, ${usd(run.cost_usd)}`}
      </p>
      {/* Takes the lane's remaining height, the same before and after the answer arrives. */}
      {report ? (
        <div
          className={`step-in flex min-h-16 flex-1 flex-col overflow-hidden rounded-md border p-3 text-sm ${run.correct ? 'border-ok/40 bg-ok/5' : 'border-bad/40 bg-bad/5'}`}
        >
          <p className="flex items-baseline justify-between gap-3">
            <span>
              Root cause: <span className="font-display text-lg text-ink">{report.root_cause_service}</span>{' '}
              <span className="text-muted">({CATEGORY_NAMES[report.category]})</span>
            </span>
            <span className={`shrink-0 text-xs font-medium ${run.correct ? 'text-ok' : 'text-bad'}`}>
              {run.correct ? '✓ right' : '✗ wrong'}
            </span>
          </p>
          {/* Clipped to the space left in the card, which depends on the window's height. */}
          <p className="mt-1.5 line-clamp-3 min-h-0 flex-1 overflow-hidden leading-relaxed text-ink/85">
            {report.summary}
          </p>
          <p className="mt-auto flex justify-between pt-2 text-xs text-muted">
            <span>confidence {percent(report.confidence)}</span>
            <a className="text-gold hover:underline" href={href({ page: 'run', id: run.id })}>
              Open this run
            </a>
          </p>
        </div>
      ) : (
        <p className="min-h-16 flex-1 rounded-md border border-dashed border-line p-3 text-sm text-muted">
          {timeline.status === 'running' ? 'Investigating…' : 'Not started'}
        </p>
      )}
    </section>
  )
}
