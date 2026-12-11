import { describe, expect, it } from 'vitest'
import { RUN } from '../test/fixtures'
import { countAt, firstItems } from './data'
import type { RecordedEvent } from './types'

const EVENTS: RecordedEvent[] = RUN.map((event, i) => ({ at_s: i * 2, event }))

describe('recorded runs', () => {
  it('shows the events that had happened by a point in the recording', () => {
    expect(countAt(EVENTS, 0)).toBe(1)
    expect(countAt(EVENTS, 5)).toBe(3)
    expect(countAt(EVENTS, 999)).toBe(EVENTS.length)
  })

  it('numbers items by position, so they keep their ids as the replay moves on', () => {
    const early = firstItems(EVENTS, 3)
    const later = firstItems(EVENTS, 6)

    expect(early.map((i) => i.id)).toEqual([1, 2, 3])
    expect(later.slice(0, 3)).toEqual(early)
  })
})
