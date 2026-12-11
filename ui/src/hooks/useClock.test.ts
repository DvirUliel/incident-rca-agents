import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useClock } from './useClock'

afterEach(() => vi.useRealTimers())

describe('useClock', () => {
  it('plays at the recorded pace times the speed, and stops at the end', () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useClock(10, true))

    act(() => vi.advanceTimersByTime(2000))
    expect(result.current.t).toBeCloseTo(2)

    act(() => result.current.setSpeed(4))
    act(() => vi.advanceTimersByTime(5000))
    expect(result.current.t).toBe(10)
    expect(result.current.playing).toBe(false)
  })

  it('keeps a seek made while playing', () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useClock(60, true))

    act(() => vi.advanceTimersByTime(1000))
    act(() => result.current.seek(30))
    act(() => vi.advanceTimersByTime(1000))

    expect(result.current.t).toBeCloseTo(31)
  })

  it('starts over when played after the end', () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useClock(5))
    act(() => result.current.seek(5))

    act(() => result.current.play())

    expect(result.current.t).toBe(0)
    expect(result.current.playing).toBe(true)
  })
})
