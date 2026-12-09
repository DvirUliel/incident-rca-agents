import { useEffect, useState } from 'react'

/** The current time, updated every second while `ticking` is true (for countdowns and clocks). */
export function useNow(ticking: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!ticking) return
    const tick = () => setNow(Date.now())
    // The stored time is from whenever the component mounted, which can be minutes ago, so
    // refresh it at once instead of showing a wrong countdown until the first interval.
    const first = setTimeout(tick, 0)
    const timer = setInterval(tick, 1000)
    return () => {
      clearTimeout(first)
      clearInterval(timer)
    }
  }, [ticking])
  return now
}
