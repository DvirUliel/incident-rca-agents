import { describe, expect, it } from 'vitest'
import { incidentRuns } from './labels'
import type { DemoIndex, DemoRunSummary, Setup } from './types'

const run = (setup: Setup, attempt: number): DemoRunSummary => ({
  id: `s-x-${setup}-${attempt}`,
  study: 's',
  scenario: 'x',
  attempt,
  setup,
  correct: true,
  root_cause_service: 'orders',
  category: 'code_change',
  cost_usd: 0.05,
  duration_s: 10,
  judge_rounds: 0,
})

describe('incidentRuns', () => {
  it('gives the runs of one incident, team first and the single agent last', () => {
    const index: DemoIndex = {
      studies: [],
      scores: [],
      scenarios: [],
      runs: [run('single_agent', 1), run('full', 2), run('no_judge', 1), run('full', 1)],
    }

    expect(incidentRuns(index, 's', 'x', 1).map((r) => r.setup)).toEqual(['full', 'no_judge', 'single_agent'])
  })
})
