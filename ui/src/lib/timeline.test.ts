import { describe, expect, it } from 'vitest'
import type { TimelineItem } from '../api/types'
import { RUN, finding } from '../test/fixtures'
import { buildTimeline, verifiedCount } from './timeline'

const items = (events = RUN): TimelineItem[] => events.map((event, i) => ({ ...event, id: i + 1 }))

describe('buildTimeline', () => {
  it('puts tool calls and findings in their worker lane, in order', () => {
    const { lanes } = buildTimeline(items())

    expect(lanes.logs.map((i) => i.kind)).toEqual(['tool_call', 'finding'])
    expect(lanes.deploy.map((i) => i.kind)).toEqual(['tool_call', 'finding'])
    expect(lanes.metrics).toEqual([])
    expect(lanes.generalist).toEqual([])
  })

  it("gives the single agent its own lane", () => {
    const { lanes } = buildTimeline(
      items([{ type: 'worker.tool_call', worker: 'generalist', tool: 'loki_query', args: {}, ok: true }]),
    )

    expect(lanes.generalist.map((i) => i.kind)).toEqual(['tool_call'])
  })

  it('keeps the latest status, the plan, the judge rounds and the report', () => {
    const timeline = buildTimeline(items())

    expect(timeline.status).toBe('succeeded')
    expect(timeline.hypotheses).toHaveLength(1)
    expect(timeline.judgeRounds).toHaveLength(1)
    expect(timeline.judgeRounds[0]?.round).toBe(1)
    expect(timeline.report?.root_cause_service).toBe('payments')
  })

  it('numbers judge rounds and files follow-up findings under their worker', () => {
    const verdict = RUN[7]!
    const followUp = { type: 'worker.finding' as const, finding: finding({ worker: 'metrics', round: 1 }) }
    const timeline = buildTimeline(items([verdict, followUp, verdict]))

    expect(timeline.judgeRounds.map((r) => r.round)).toEqual([1, 2])
    expect(timeline.lanes.metrics).toHaveLength(1)
  })

  it('shows why a run failed', () => {
    const timeline = buildTimeline(items([{ type: 'status', status: 'failed', error: 'timed out after 600s' }]))

    expect(timeline.status).toBe('failed')
    expect(timeline.error).toBe('timed out after 600s')
  })
})

describe('verifiedCount', () => {
  it('counts verified checks', () => {
    const verdict = RUN[7]!
    if (verdict.type !== 'judge.verdict') throw new Error('fixture changed')
    expect(verifiedCount(verdict.evidence_checks)).toBe('1/2')
  })
})
