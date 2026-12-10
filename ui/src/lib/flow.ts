import { FINISHED, WORKERS, isSpecialist, type Finding, type WorkerKind } from '../api/types'
import type { Timeline } from './timeline'

export type AgentId = 'planner' | WorkerKind | 'judge' | 'reporter'

export const AGENT_NAMES: Record<AgentId | Finding['worker'], string> = {
  planner: 'Planner',
  logs: 'Logs',
  metrics: 'Metrics',
  deploy: 'Deploy',
  generalist: 'Single agent',
  judge: 'Judge',
  reporter: 'Reporter',
}

export type AgentState = 'idle' | 'active' | 'done' | 'failed'
// "returning": the Judge is handing a worker follow-up work, along its own return arrow.
export type EdgeState = 'idle' | 'flowing' | 'returning' | 'done'

export type Edge = { from: AgentId; to: AgentId; state: EdgeState }
export type Assignment = { round: number; objective: string }

export type Flow = {
  agents: Record<AgentId, AgentState>
  edges: Edge[]
  // The agent the run is busy with, so the detail panel can follow it.
  focus: AgentId
  assignments: Record<WorkerKind, Assignment[]>
}

/**
 * Where the run is, for the diagram. The graph runs Planner → workers → Judge, and the Judge
 * either accepts (→ Reporter) or sends follow-ups back to some workers. Everything here is
 * derived from the same events as the timeline, so a replay animates exactly like the live run.
 */
function running(timeline: Timeline): boolean {
  return timeline.status !== null && !FINISHED.has(timeline.status)
}

export function buildFlow(timeline: Timeline): Flow {
  const isRunning = running(timeline)
  const planned = timeline.hypotheses.length > 0
  const assignments = assignmentsOf(timeline)

  const workers = {} as Record<WorkerKind, AgentState>
  const currentRound = {} as Record<WorkerKind, number>
  // A worker that has its task but hasn't made a tool call for it yet: the task is in transit.
  const receiving = {} as Record<WorkerKind, boolean>
  for (const worker of WORKERS) {
    const lane = timeline.lanes[worker]
    const findings = lane.filter((item) => item.kind === 'finding')
    const sinceLastFinding = lane.slice(lane.findLastIndex((item) => item.kind === 'finding') + 1)
    const assigned = planned ? assignments[worker].length : 0
    const open = assigned > findings.length
    const last = findings.at(-1)
    currentRound[worker] = assignments[worker][findings.length]?.round ?? 0
    workers[worker] =
      open && isRunning
        ? 'active'
        : last?.finding.status === 'failed'
          ? 'failed'
          : findings.length > 0
            ? 'done'
            : 'idle'
    receiving[worker] = workers[worker] === 'active' && sinceLastFinding.length === 0
  }
  const anyOpen = WORKERS.some((w) => workers[w] === 'active')
  const anyFinding = WORKERS.some((w) => timeline.lanes[w].some((item) => item.kind === 'finding'))

  // One Judge round per batch of work: the Planner's, plus one per verdict that sent work back.
  const batches = 1 + timeline.judgeRounds.filter((r) => r.verdict.follow_ups.length > 0).length
  const judging = isRunning && !anyOpen && anyFinding && timeline.judgeRounds.length < batches
  const reporting =
    isRunning && !anyOpen && !judging && timeline.judgeRounds.length > 0 && timeline.report === null

  const agents: Record<AgentId, AgentState> = {
    planner: planned ? 'done' : isRunning ? 'active' : 'idle',
    ...workers,
    judge: judging ? 'active' : timeline.judgeRounds.length > 0 ? 'done' : 'idle',
    reporter: reporting ? 'active' : timeline.report ? 'done' : 'idle',
  }

  const edges: Edge[] = [
    ...WORKERS.map((w): Edge => ({
      from: 'planner',
      to: w,
      // Dots only while the task is being handed over; after that the worker's glow shows it's busy.
      state: receiving[w] && currentRound[w] === 0 ? 'flowing' : planned ? 'done' : 'idle',
    })),
    ...WORKERS.map((w): Edge => ({
      from: w,
      to: 'judge',
      state:
        judging && agents[w] !== 'idle'
            ? 'flowing'
            : timeline.judgeRounds.length > 0 && agents[w] !== 'idle'
              ? 'done'
              : 'idle',
    })),
    // The loop back: only drawn for workers the Judge has sent back at least once.
    ...WORKERS.filter((w) => assignments[w].length > 1).map(
      (w): Edge => ({ from: 'judge', to: w, state: receiving[w] && currentRound[w] > 0 ? 'returning' : 'done' }),
    ),
    { from: 'judge', to: 'reporter', state: reporting ? 'flowing' : timeline.report ? 'done' : 'idle' },
  ]

  return { agents, edges, focus: focusOf(timeline, agents), assignments }
}

function assignmentsOf(timeline: Timeline): Record<WorkerKind, Assignment[]> {
  const result: Record<WorkerKind, Assignment[]> = { logs: [], metrics: [], deploy: [] }
  for (const worker of WORKERS) {
    const task = timeline.tasks.find((t) => t.worker === worker)
    // Runs saved before tasks were streamed still had one task per worker.
    result[worker].push({ round: 0, objective: task?.objective ?? '' })
  }
  timeline.judgeRounds.forEach((round, i) => {
    for (const task of round.verdict.follow_ups) {
      if (isSpecialist(task.worker)) result[task.worker].push({ round: i + 1, objective: task.objective })
    }
  })
  return result
}

function focusOf(timeline: Timeline, agents: Record<AgentId, AgentState>): AgentId {
  for (const id of ['planner', 'judge'] as const) {
    if (agents[id] === 'active') return id
  }
  // While the Reporter writes, its panel has nothing to show yet; the verdict it works from does.
  if (agents.reporter === 'active') return 'judge'
  // Otherwise the worker that did something most recently.
  let latest: { id: number; worker: WorkerKind } | null = null
  for (const worker of WORKERS) {
    const last = timeline.lanes[worker].at(-1)
    if (last && (!latest || last.id > latest.id)) latest = { id: last.id, worker }
  }
  if (latest && agents[latest.worker] === 'active') return latest.worker
  // Once it's over, the Judge's verdict is the most useful panel (the report is beside it).
  if (agents.judge === 'done' && !running(timeline)) return 'judge'
  return latest?.worker ?? 'planner'
}
