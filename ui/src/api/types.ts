// Names for the generated API types. Regenerate them with `npm run gen:api`.
import type { components as InvestigatorApi } from './investigator.gen'
import type { components as LabApi } from './lab.gen'

type Schemas = InvestigatorApi['schemas']

export type CreateInvestigation = Schemas['CreateInvestigation']
export type InvestigationSummary = Schemas['InvestigationSummary']
export type InvestigationDetail = Schemas['InvestigationDetail']
export type InvestigationResult = Schemas['InvestigationResult']
export type InvestigationEvent = Schemas['InvestigationEvent']
export type RCAReport = Schemas['RCAReport']
export type Hypothesis = Schemas['Hypothesis']
export type Task = Schemas['Task']
export type Finding = Schemas['Finding']
export type Evidence = Schemas['Evidence']
export type EvidenceCheck = Schemas['EvidenceCheck']
export type JudgeReview = Schemas['JudgeReview']
export type LLMCall = Schemas['LLMCall']

export type Status = InvestigationSummary['status']
// The specialists the diagram draws. The API also knows a 'generalist', the single agent of
// the comparison study, which only runs from the eval runner and never through the UI.
export type WorkerKind = Exclude<Finding['worker'], 'generalist'>
export type EventType = InvestigationEvent['type']

/** An event plus the id the server saved it under (the SSE id). */
export type TimelineItem = InvestigationEvent & { id: number }

export type LabScenario = LabApi['schemas']['LabScenario']
export type LabStatus = LabApi['schemas']['LabStatus']

export const FINISHED: ReadonlySet<Status> = new Set(['succeeded', 'failed'])
export const WORKERS: readonly WorkerKind[] = ['logs', 'metrics', 'deploy']

export function isSpecialist(worker: Finding['worker']): worker is WorkerKind {
  return worker !== 'generalist'
}
