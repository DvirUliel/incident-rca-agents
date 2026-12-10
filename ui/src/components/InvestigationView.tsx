import { useEffect, useMemo, useState } from 'react'
import { FINISHED } from '../api/types'
import { useInvestigation } from '../hooks/useInvestigation'
import { useInvestigationEvents } from '../hooks/useInvestigationEvents'
import { useNow } from '../hooks/useNow'
import { SPEEDS, useReplay } from '../hooks/useReplay'
import { buildFlow, type AgentId } from '../lib/flow'
import { elapsed } from '../lib/format'
import { buildTimeline } from '../lib/timeline'
import { AgentDetail } from './AgentDetail'
import { FlowGraph } from './FlowGraph'
import { ReportPanel } from './ReportPanel'
import { RunFooter } from './RunFooter'
import { StatusBadge } from './StatusBadge'

type Props = { id: string; onFinished: () => void }

/** One investigation: the agent diagram, the chosen agent's details, the report. Render with `key={id}`. */
export function InvestigationView({ id, onFinished }: Props) {
  const { items, connection } = useInvestigationEvents(id)
  const replay = useReplay(items)
  const live = useMemo(() => buildTimeline(items), [items])
  // What's on screen: the live run, or the replay of it.
  const timeline = useMemo(() => buildTimeline(replay.items), [replay.items])
  const flow = useMemo(() => buildFlow(timeline), [timeline])
  const finished = live.status !== null && FINISHED.has(live.status)
  const detail = useInvestigation(id, finished)
  const checks = useMemo(() => timeline.judgeRounds.flatMap((r) => r.checks), [timeline])
  // The panel follows the busy agent until you pick one yourself.
  const [picked, setPicked] = useState<AgentId | null>(null)
  const selected = picked ?? flow.focus
  const runningLive = live.status !== null && !finished && !replay.replaying
  const now = useNow(runningLive)
  const startedAt = detail ? Date.parse(detail.started_at ?? detail.created_at) : null

  useEffect(() => {
    if (finished) onFinished()
  }, [finished, onFinished])

  function startReplay() {
    setPicked(null)
    replay.start()
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="grid min-h-0 flex-1 lg:grid-cols-[minmax(0,1fr)_26rem]">
        <section className="flex min-h-0 flex-col">
          <header className="flex items-start justify-between gap-4 px-6 pt-6">
            <h2 className="font-display text-2xl text-ink">{detail?.alert ?? 'Investigation'}</h2>
            <div className="flex shrink-0 items-center gap-3">
              {connection === 'reconnecting' && <span className="text-xs text-signal">reconnecting…</span>}
              {runningLive && startedAt !== null && (
                <span className="font-mono text-sm tabular-nums text-muted" aria-label="Elapsed time">
                  {elapsed(now - startedAt)}
                </span>
              )}
              {finished && replay.replaying && (
                <>
                  <div role="group" aria-label="Replay speed" className="flex rounded-md border border-line">
                    {SPEEDS.map((speed) => (
                      <button
                        key={speed}
                        aria-pressed={replay.speed === speed}
                        onClick={() => replay.setSpeed(speed)}
                        className="px-2 py-1 text-xs text-muted tabular-nums aria-pressed:bg-gold/15 aria-pressed:text-gold"
                      >
                        {speed}×
                      </button>
                    ))}
                  </div>
                  <button className="button" onClick={replay.togglePause}>
                    {replay.paused ? 'Resume' : 'Pause'}
                  </button>
                </>
              )}
              {finished && (
                <button className="button" onClick={replay.replaying ? replay.stop : startReplay}>
                  {replay.replaying ? 'Stop replay' : 'Replay'}
                </button>
              )}
              {timeline.status && <StatusBadge status={timeline.status} />}
            </div>
          </header>
          {timeline.error && (
            <p role="alert" className="mx-6 mt-3 rounded-md border border-bad/40 bg-bad/10 p-3 text-sm text-bad">
              {timeline.error}
            </p>
          )}
          <div className="px-6 py-4">
            <FlowGraph flow={flow} timeline={timeline} selected={selected} onSelect={setPicked} />
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto border-t border-line">
            <AgentDetail key={selected} agent={selected} flow={flow} timeline={timeline} />
          </div>
        </section>
        <aside className="flex min-h-0 flex-col border-line lg:border-l">
          <ReportPanel
            report={replay.replaying ? timeline.report : (timeline.report ?? detail?.result?.report ?? null)}
            checks={checks}
            firedAt={detail?.fired_at ?? null}
            status={timeline.status}
          />
        </aside>
      </div>
      <RunFooter detail={detail} />
    </div>
  )
}
