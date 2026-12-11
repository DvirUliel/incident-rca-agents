// The files `evals/demo.py` exports into public/demo/ (D50). Written by hand, because the
// export isn't an API with an OpenAPI schema; keep in step with the Pydantic models there.
import type { InvestigationEvent, InvestigationResult, RCAReport } from '../api/types'

export type Setup = 'full' | 'no_judge' | 'single_agent'
export type Split = 'tuned' | 'held_out' | 'hard'

export type Study = { id: string; title: string; question: string; results_file: string }

export type SetupScore = {
  study: string
  setup: Setup
  split: Split
  runs: number
  correct: number
  mean_cost_usd: number | null
  mean_duration_s: number | null
}

export type DemoScenario = {
  name: string
  split: Split
  alert: string
  ground_truth: { services: string[]; categories: RCAReport['category'][]; mechanism: string }
}

export type DemoRunSummary = {
  id: string
  study: string
  scenario: string
  // Runs of one study with the same scenario and attempt investigated the same incident.
  attempt: number
  setup: Setup
  correct: boolean
  root_cause_service: string
  category: RCAReport['category']
  cost_usd: number | null
  duration_s: number
  judge_rounds: number
}

export type RecordedEvent = { at_s: number; event: InvestigationEvent }

export type DemoRun = DemoRunSummary & { result: InvestigationResult; events: RecordedEvent[] }

export type DemoIndex = {
  studies: Study[]
  scores: SetupScore[]
  scenarios: DemoScenario[]
  runs: DemoRunSummary[]
}
