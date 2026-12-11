import type { RCAReport } from '../api/types'
import type { DemoIndex, DemoRunSummary, DemoScenario, Setup } from './types'

export const SETUPS: readonly Setup[] = ['full', 'no_judge', 'single_agent']

export const SETUP_NAMES: Record<Setup, string> = {
  full: 'Team with Judge',
  no_judge: 'Team, no Judge',
  single_agent: 'Single agent',
}

export const SETUP_DESCRIPTIONS: Record<Setup, string> = {
  full: 'Planner, three specialists on a small model, a Judge that re-runs every cited query',
  no_judge: 'The same team, with the findings going straight to the Reporter',
  single_agent: 'One agent on the strong model, with every tool and the same total budget',
}

export const CATEGORY_NAMES: Record<RCAReport['category'], string> = {
  code_change: 'code change',
  config_change: 'config change',
  dependency_latency: 'slow dependency',
  dependency_error: 'failing dependency',
  resource_exhaustion: 'resource exhaustion',
  infrastructure: 'infrastructure',
  unknown: 'unknown',
}

export function scenarioOf(index: DemoIndex, name: string): DemoScenario | undefined {
  return index.scenarios.find((s) => s.name === name)
}

/** The runs that investigated one incident, in setup order. */
export function incidentRuns(index: DemoIndex, study: string, scenario: string, attempt: number): DemoRunSummary[] {
  const runs = index.runs.filter((r) => r.study === study && r.scenario === scenario && r.attempt === attempt)
  return runs.sort((a, b) => SETUPS.indexOf(a.setup) - SETUPS.indexOf(b.setup))
}

export function realCause(scenario: DemoScenario): string {
  const { services, categories } = scenario.ground_truth
  return `${services[0]} (${categories.map((c) => CATEGORY_NAMES[c]).join(' or ')})`
}
