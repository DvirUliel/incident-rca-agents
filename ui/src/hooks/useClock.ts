import { useEffect, useRef, useState } from 'react'

export const CLOCK_SPEEDS = [1, 2, 4] as const
export type ClockSpeed = (typeof CLOCK_SPEEDS)[number]

const TICK_MS = 100

export type Clock = {
  // Seconds into the recording.
  t: number
  end: number
  playing: boolean
  speed: ClockSpeed
  play: () => void
  pause: () => void
  seek: (t: number) => void
  setSpeed: (speed: ClockSpeed) => void
}

/**
 * A playback clock for recorded runs, at the pace they really ran (times a speed). Two runs
 * driven by one clock stay in step, which is what the side-by-side view needs.
 */
export function useClock(end: number, autoplay = false, initialSpeed: ClockSpeed = 1): Clock {
  const [t, setT] = useState(0)
  const [playing, setPlaying] = useState(autoplay)
  const [speed, setSpeed] = useState<ClockSpeed>(initialSpeed)
  // The timer and `seek` both move the position; the ref keeps them from undoing each other.
  const position = useRef(0)

  function moveTo(to: number) {
    position.current = Math.max(0, Math.min(end, to))
    setT(position.current)
  }

  useEffect(() => {
    if (!playing) return
    // Measured, not counted: timers drift and slow down in background tabs.
    let last = performance.now()
    const timer = setInterval(() => {
      const now = performance.now()
      position.current = Math.min(end, position.current + ((now - last) / 1000) * speed)
      last = now
      setT(position.current)
      if (position.current >= end) setPlaying(false)
    }, TICK_MS)
    return () => clearInterval(timer)
  }, [playing, speed, end])

  return {
    t,
    end,
    playing,
    speed,
    play: () => {
      if (position.current >= end) moveTo(0) // Play after the end starts over.
      setPlaying(true)
    },
    pause: () => setPlaying(false),
    seek: moveTo,
    setSpeed,
  }
}
