import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { FakeEventSource } from '../test/fakeEventSource'
import { ID, RUN } from '../test/fixtures'
import { useInvestigationEvents } from './useInvestigationEvents'

beforeEach(() => {
  FakeEventSource.instances = []
  vi.stubGlobal('EventSource', FakeEventSource)
})
afterEach(() => vi.unstubAllGlobals())

describe('useInvestigationEvents', () => {
  it('opens the stream for the investigation and collects events with their ids', () => {
    const { result } = renderHook(() => useInvestigationEvents(ID))
    const source = FakeEventSource.latest()

    act(() => {
      source.open()
      source.emitAll(RUN.slice(0, 3))
    })

    expect(source.url).toBe(`/api/investigations/${ID}/events`)
    expect(result.current.connection).toBe('open')
    expect(result.current.items.map((i) => [i.id, i.type])).toEqual([
      [1, 'status'],
      [2, 'status'],
      [3, 'planner.hypotheses'],
    ])
  })

  it('closes the stream itself after the final status, so the browser does not reconnect', () => {
    const { result } = renderHook(() => useInvestigationEvents(ID))
    const source = FakeEventSource.latest()

    act(() => source.emitAll(RUN))

    expect(source.readyState).toBe(FakeEventSource.CLOSED)
    expect(result.current.connection).toBe('closed')
    expect(result.current.items).toHaveLength(RUN.length)
  })

  it('shows a dropped connection and skips events it already has', () => {
    const { result } = renderHook(() => useInvestigationEvents(ID))
    const source = FakeEventSource.latest()

    act(() => {
      source.emitAll(RUN.slice(0, 2))
      source.drop()
    })
    expect(result.current.connection).toBe('reconnecting')

    act(() => {
      source.open()
      source.emit(2, RUN[1]!) // Already seen.
      source.emit(3, RUN[2]!)
    })
    expect(result.current.items.map((i) => i.id)).toEqual([1, 2, 3])
  })

  it('closes the stream when the component goes away', () => {
    const { unmount } = renderHook(() => useInvestigationEvents(ID))
    unmount()

    expect(FakeEventSource.latest().readyState).toBe(FakeEventSource.CLOSED)
  })
})
