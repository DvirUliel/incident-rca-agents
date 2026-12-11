import type { TimelineItem } from '../api/types'
import type { DemoIndex, DemoRun, RecordedEvent } from './types'

// Served next to the page, so the demo needs no server of its own.
const BASE = `${import.meta.env.BASE_URL}demo`

async function load<T>(path: string): Promise<T> {
  const response = await fetch(`${BASE}/${path}`)
  if (!response.ok) throw new Error(`Couldn't load ${path} (HTTP ${response.status})`)
  return (await response.json()) as T
}

// Files never change while the page is open, so each is fetched once.
const cache = new Map<string, Promise<unknown>>()

function cached<T>(path: string): Promise<T> {
  let promise = cache.get(path)
  if (!promise) {
    promise = load<T>(path)
    // A failed load may work next time (a flaky connection), so it isn't kept.
    promise.catch(() => cache.delete(path))
    cache.set(path, promise)
  }
  return promise as Promise<T>
}

export const demo = {
  index: () => cached<DemoIndex>('index.json'),
  run: (id: string) => cached<DemoRun>(`runs/${encodeURIComponent(id)}.json`),
}

/** How many events had happened `t` seconds into the run. */
export function countAt(events: readonly RecordedEvent[], t: number): number {
  const next = events.findIndex((e) => e.at_s > t)
  return next === -1 ? events.length : next
}

/** The first `count` events as timeline items. Ids are positions, so they stay put as a replay moves on. */
export function firstItems(events: readonly RecordedEvent[], count: number): TimelineItem[] {
  return events.slice(0, count).map((e, i) => ({ ...e.event, id: i + 1 }))
}

/** When a recorded run ended: its last event. */
export const endOf = (events: readonly RecordedEvent[]) => events.at(-1)?.at_s ?? 0
