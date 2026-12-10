import type {
  EvidenceCheck,
  Finding,
  Hypothesis,
  JudgeReview,
  RCAReport,
  Status,
  Task,
  TimelineItem,
  WorkerKind,
} from '../api/types'
import { isSpecialist } from '../api/types'

export type LaneItem =
  | { kind: 'tool_call'; id: number; tool: string; args: Record<string, unknown>; ok: boolean }
  | { kind: 'finding'; id: number; finding: Finding }

export type JudgeRound = {
  id: number
  round: number
  verdict: JudgeReview
  checks: EvidenceCheck[]
}

export type Timeline = {
  status: Status | null
  error: string | null
  hypotheses: Hypothesis[]
  tasks: Task[]
  lanes: Record<WorkerKind, LaneItem[]>
  judgeRounds: JudgeRound[]
  report: RCAReport | null
}

/** Folds the event list into what the page shows: one lane per worker, Judge rounds, report. */
export function buildTimeline(items: readonly TimelineItem[]): Timeline {
  const timeline: Timeline = {
    status: null,
    error: null,
    hypotheses: [],
    tasks: [],
    lanes: { logs: [], metrics: [], deploy: [] },
    judgeRounds: [],
    report: null,
  }
  for (const item of items) {
    switch (item.type) {
      case 'status':
        timeline.status = item.status
        timeline.error = item.error
        break
      case 'planner.hypotheses':
        timeline.hypotheses = item.hypotheses
        timeline.tasks = item.tasks ?? [] // Older runs saved no tasks.
        break
      case 'worker.tool_call':
        if (!isSpecialist(item.worker)) break
        timeline.lanes[item.worker].push({
          kind: 'tool_call',
          id: item.id,
          tool: item.tool,
          args: item.args,
          ok: item.ok,
        })
        break
      case 'worker.finding':
        if (!isSpecialist(item.finding.worker)) break
        timeline.lanes[item.finding.worker].push({ kind: 'finding', id: item.id, finding: item.finding })
        break
      case 'judge.verdict':
        timeline.judgeRounds.push({
          id: item.id,
          round: timeline.judgeRounds.length + 1,
          verdict: item.verdict,
          checks: item.evidence_checks,
        })
        break
      case 'report':
        timeline.report = item.report
        break
    }
  }
  return timeline
}

export function verifiedCount(checks: readonly EvidenceCheck[]): string {
  return `${checks.filter((c) => c.verified).length}/${checks.length}`
}
