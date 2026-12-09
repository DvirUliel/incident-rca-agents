import { describe, expect, it } from 'vitest'
import type { InvestigationEvent, TimelineItem } from '../api/types'
import { RUN, finding } from '../test/fixtures'
import { buildFlow } from './flow'
import { buildTimeline } from './timeline'

const items = (events: InvestigationEvent[]): TimelineItem[] => events.map((e, i) => ({ ...e, id: i + 1 }))
const flowAfter = (events: InvestigationEvent[]) => buildFlow(buildTimeline(items(events)))

describe('buildFlow', () => {
  it('starts with the Planner working', () => {
    const flow = flowAfter(RUN.slice(0, 2))

    expect(flow.agents.planner).toBe('active')
    expect(flow.focus).toBe('planner')
    expect(flow.edges.every((e) => e.state === 'idle')).toBe(true)
  })

  it('sends each worker its task, and follows the worker that acted last', () => {
    const flow = flowAfter(RUN.slice(0, 5))

    expect(flow.agents).toMatchObject({ planner: 'done', logs: 'active', metrics: 'active', deploy: 'active' })
    // Only a worker that hasn't started yet still has its task in transit.
    expect(flow.edges.find((e) => e.to === 'metrics')?.state).toBe('flowing')
    expect(flow.edges.find((e) => e.to === 'logs')?.state).toBe('done')
    expect(flow.assignments.logs).toEqual([{ round: 0, objective: 'Find payments errors' }])
    expect(flow.focus).toBe('deploy')
  })

  it('stops the task flow to a worker that finished while others still work', () => {
    const flow = flowAfter([...RUN.slice(0, 5), { type: 'worker.finding', finding: finding({ worker: 'deploy' }) }])

    expect(flow.agents).toMatchObject({ deploy: 'done', logs: 'active', metrics: 'active' })
    expect(flow.edges.filter((e) => e.from === 'planner').map((e) => [e.to, e.state])).toEqual([
      ['logs', 'done'],
      ['metrics', 'flowing'],
      ['deploy', 'done'],
    ])
  })

  it('hands the findings to the Judge once every worker is done', () => {
    const done = [...RUN.slice(0, 7), { type: 'worker.finding', finding: finding({ worker: 'metrics' }) }]
    const flow = flowAfter(done as InvestigationEvent[])

    expect(flow.agents.judge).toBe('active')
    expect(flow.edges.filter((e) => e.to === 'judge').map((e) => e.state)).toEqual(['flowing', 'flowing', 'flowing'])
  })

  it('shows work sent back by the Judge as a returning flow', () => {
    const sentBack: InvestigationEvent[] = [
      ...RUN.slice(0, 7),
      { type: 'worker.finding', finding: finding({ worker: 'metrics' }) },
      {
        type: 'judge.verdict',
        verdict: {
          decision: 'needs_more',
          assessment: 'Check the deploy time.',
          follow_ups: [{ worker: 'deploy', objective: 'When did 1.4.0 ship?' }],
        },
        evidence_checks: [],
      },
    ]
    const flow = flowAfter(sentBack)

    expect(flow.agents).toMatchObject({ deploy: 'active', logs: 'done', judge: 'done' })
    // Its findings went in along one arrow; the follow-up comes back along a second one.
    expect(flow.edges.find((e) => e.from === 'judge' && e.to === 'deploy')?.state).toBe('returning')
    expect(flow.edges.find((e) => e.from === 'deploy' && e.to === 'judge')?.state).toBe('done')
    expect(flow.edges.some((e) => e.from === 'judge' && e.to === 'logs')).toBe(false)
    expect(flow.assignments.deploy.at(-1)).toEqual({ round: 1, objective: 'When did 1.4.0 ship?' })
  })

  it('keeps the verdict in view while the Reporter writes', () => {
    const judged: InvestigationEvent[] = [
      ...RUN.slice(0, 7),
      { type: 'worker.finding', finding: finding({ worker: 'metrics' }) },
      RUN[7]!, // the Judge accepts
    ]
    const flow = flowAfter(judged)

    expect(flow.agents).toMatchObject({ judge: 'done', reporter: 'active' })
    expect(flow.focus).toBe('judge')
  })

  it('ends with the Reporter done, nothing moving, and the Judge in focus', () => {
    const flow = flowAfter(RUN)

    expect(flow.agents.reporter).toBe('done')
    expect(flow.focus).toBe('judge')
    expect(flow.edges.some((e) => e.state === 'flowing' || e.state === 'returning')).toBe(false)
  })
})
