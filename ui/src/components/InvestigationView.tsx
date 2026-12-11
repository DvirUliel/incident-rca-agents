import { useEffect, useMemo, useState } from 'react'
import { FINISHED } from '../api/types'
import { useInvestigation } from '../hooks/useInvestigation'
import { useInvestigationEvents } from '../hooks/useInvestigationEvents'
import { useNow } from '../hooks/useNow'
import { SPEEDS, useReplay } from '../hooks/useReplay'
import type { AgentId } from '../lib/flow'
import { elapsed } from '../lib/format'
import { buildTimeline } from '../lib/timeline'
import { RunView } from './RunView'

type Props = { id: string; onFinished: () => void }

/** A live (or saved) investigation from the API, with a paced replay. Render with `key={id}`. */
export function InvestigationView({ id, onFinished }: Props) {
  const { items, connection } = useInvestigationEvents(id)
  const replay = useReplay(items)
  const live = useMemo(() => buildTimeline(items), [items])
  // What's on screen: the live run, or the replay of it.
  const timeline = useMemo(() => buildTimeline(replay.items), [replay.items])
  const finished = live.status !== null && FINISHED.has(live.status)
  const detail = useInvestigation(id, finished)
  const [picked, setPicked] = useState<AgentId | null>(null)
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
    <RunView
      title={detail?.alert ?? 'Investigation'}
      timeline={timeline}
      controls={
        <>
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
        </>
      }
      // During a replay the report appears when the replay reaches it.
      report={replay.replaying ? null : detail?.result?.report}
      grafanaFrom={detail?.fired_at ?? null}
      result={detail?.result ?? null}
      picked={picked}
      onPick={setPicked}
    />
  )
}
