import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useNow } from './useNow'

afterEach(() => vi.useRealTimers())

describe('useNow', () => {
  it('catches up at once when ticking starts long after mounting', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-10T10:00:00Z'))
    const { result, rerender } = renderHook(({ ticking }) => useNow(ticking), { initialProps: { ticking: false } })

    vi.setSystemTime(new Date('2026-12-10T10:06:00Z')) // the page sat open for 6 minutes
    rerender({ ticking: true })
    act(() => vi.advanceTimersByTime(0))

    expect(result.current).toBe(Date.parse('2026-12-10T10:06:00Z'))
  })
})
