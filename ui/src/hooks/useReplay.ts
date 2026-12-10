import { useEffect, useState } from 'react'
import type { EventType, TimelineItem } from '../api/types'

// How long to wait before showing each kind of event, in ms at normal speed. The wait is when
// the agent producing it looks busy. Tool calls are quick; the report waits longest, because
// the Judge's verdict is on screen meanwhile and takes a while to read.
const BEFORE: Record<EventType, number> = {
  status: 400,
  'planner.hypotheses': 2000,
  'worker.tool_call': 600,
  'worker.finding': 1500,
  'judge.verdict': 3000,
  report: 6000,
}

// Right after the Planner sends tasks, or the Judge sends work back, the dots on those arrows
// are the point of interest, so the replay lingers there.
function handover(previous: TimelineItem | undefined): number {
  if (previous?.type === 'planner.hypotheses') return 1500
  if (previous?.type === 'judge.verdict' && previous.verdict.follow_ups.length > 0) return 3000
  return 0
}

export const SPEEDS = [0.5, 1, 2] as const
export type Speed = (typeof SPEEDS)[number]

type Replay = {
  items: readonly TimelineItem[]
  replaying: boolean
  paused: boolean
  speed: Speed
  start: () => void
  stop: () => void
  togglePause: () => void
  setSpeed: (speed: Speed) => void
}

/**
 * Plays a finished run's saved events back at a readable pace, with pause and speed. While
 * idle it passes the items through untouched, so a live run is shown as it arrives.
 */
export function useReplay(all: readonly TimelineItem[]): Replay {
  const [shown, setShown] = useState<number | null>(null)
  const [paused, setPaused] = useState(false)
  const [speed, setSpeed] = useState<Speed>(1)

  useEffect(() => {
    if (shown === null || paused) return
    const next = all[shown]
    if (!next) return // Finished: `replaying` below turns false by itself.
    const timer = setTimeout(() => setShown(shown + 1), (BEFORE[next.type] + handover(all[shown - 1])) / speed)
    return () => clearTimeout(timer)
  }, [shown, all, paused, speed])

  const replaying = shown !== null && shown < all.length
  return {
    items: replaying ? all.slice(0, shown) : all,
    replaying,
    paused,
    speed,
    start: () => {
      setPaused(false)
      setShown(0)
    },
    stop: () => setShown(null),
    togglePause: () => setPaused((p) => !p),
    setSpeed,
  }
}
