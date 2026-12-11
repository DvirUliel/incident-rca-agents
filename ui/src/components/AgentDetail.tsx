import type { EvidenceCheck } from '../api/types'
import { AGENT_NAMES, type AgentId, type Assignment, type Flow } from '../lib/flow'
import { percent } from '../lib/format'
import { verifiedCount, type JudgeRound, type LaneItem, type Timeline } from '../lib/timeline'

type Props = { agent: AgentId; flow: Flow; timeline: Timeline }

/** What one agent was asked, what it did step by step, and what it concluded. */
export function AgentDetail({ agent, flow, timeline }: Props) {
  return (
    <section aria-label={`${AGENT_NAMES[agent]} details`} className="space-y-4 p-6 text-sm">
      <h3 className="font-display text-xl text-ink">{AGENT_NAMES[agent]}</h3>
      {agent === 'planner' ? (
        <PlannerDetail timeline={timeline} />
      ) : agent === 'judge' ? (
        <JudgeDetail rounds={timeline.judgeRounds} />
      ) : agent === 'reporter' ? (
        <ReporterDetail timeline={timeline} />
      ) : (
        <WorkerDetail
          assignments={agent === 'generalist' ? [] : flow.assignments[agent]}
          note={agent === 'generalist' ? GENERALIST_NOTE : null}
          lane={timeline.lanes[agent]}
          checks={timeline.judgeRounds.flatMap((r) => r.checks).filter((c) => c.worker === agent)}
          // The single agent needs no plan: it starts from the alert.
          planned={agent === 'generalist' ? timeline.status !== null : timeline.hypotheses.length > 0}
        />
      )}
    </section>
  )
}

const muted = (text: string) => <p className="text-muted">{text}</p>

const GENERALIST_NOTE =
  'Works alone from the alert, with every tool the three specialists have between them and their combined budget of 18 tool calls.'

function PlannerDetail({ timeline }: { timeline: Timeline }) {
  if (timeline.hypotheses.length === 0) {
    return muted(timeline.status === 'failed' ? 'No plan.' : 'Reading the alert and the service map…')
  }
  return (
    <>
      <div>
        <h4 className="card-title">Hypotheses, most likely first</h4>
        <ol className="list-decimal space-y-1.5 pl-5">
          {timeline.hypotheses.map((h) => (
            <li key={`${h.service}:${h.description}`} className="step-in">
              <span className="font-medium text-gold">{h.service}</span>: {h.description}
            </li>
          ))}
        </ol>
      </div>
      {timeline.tasks.length > 0 && (
        <div>
          <h4 className="card-title">Tasks sent</h4>
          <ul className="space-y-1.5">
            {timeline.tasks.map((task) => (
              <li key={task.worker} className="step-in">
                <span className="font-medium">{AGENT_NAMES[task.worker]}</span>: {task.objective}
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  )
}

function WorkerDetail({
  assignments,
  note,
  lane,
  checks,
  planned,
}: {
  assignments: Assignment[]
  note: string | null
  lane: LaneItem[]
  checks: EvidenceCheck[]
  planned: boolean
}) {
  if (!planned) return muted('Waiting for a task from the Planner.')
  const stepNumbers = numberSteps(lane)
  const rejected = checks.filter((c) => !c.verified)
  return (
    <>
      <div className="space-y-2">
        {note && <p className="rounded-md border border-line p-3">{note}</p>}
        {assignments.map((a) => (
          <div
            key={a.round}
            className={`rounded-md border p-3 ${a.round === 0 ? 'border-line' : 'border-signal/40 bg-signal/10'}`}
          >
            <p className="text-xs text-muted">
              {a.round === 0 ? 'Task from the Planner' : `Sent back by the Judge, round ${a.round}`}
            </p>
            <p className="mt-0.5">{a.objective || 'Investigate the alert (this run saved no task text).'}</p>
          </div>
        ))}
      </div>

      {lane.length === 0 ? (
        muted('Starting…')
      ) : (
        <ol className="space-y-2">
          {lane.map((item) =>
            item.kind === 'tool_call' ? (
              <ToolStep key={item.id} item={item} n={stepNumbers.get(item.id) ?? 0} />
            ) : (
              <FindingStep key={item.id} item={item} />
            ),
          )}
        </ol>
      )}

      {rejected.length > 0 && (
        <div className="rounded-md border border-bad/40 bg-bad/10 p-3">
          <p className="text-xs font-medium text-bad">Rejected by the Judge</p>
          <ul className="mt-1 space-y-1 text-xs">
            {rejected.map((c) => (
              <li key={`${c.round}:${c.evidence.query}:${c.evidence.snippet}`}>
                <span className="font-mono text-ink/80">{c.evidence.tool}</span>: {c.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  )
}

// Tool calls are numbered 1, 2, 3…; findings in between don't count as steps.
function numberSteps(lane: LaneItem[]): Map<number, number> {
  const calls = lane.filter((item) => item.kind === 'tool_call')
  return new Map(calls.map((item, i) => [item.id, i + 1]))
}

// The argument worth showing in one line: the query, if the tool has one.
function headline(args: Record<string, unknown>): string {
  const preferred = ['logql', 'promql', 'query', 'service', 'deploy_id']
  const key = preferred.find((k) => typeof args[k] === 'string') ?? Object.keys(args)[0]
  return key === undefined ? '' : String(args[key])
}

function ToolStep({ item, n }: { item: Extract<LaneItem, { kind: 'tool_call' }>; n: number }) {
  const summary = headline(item.args)
  return (
    <li className="step-in">
      <details className="group">
        <summary className="flex cursor-pointer list-none items-baseline gap-3">
          <span className="w-5 shrink-0 text-right text-xs tabular-nums text-muted">{n}</span>
          <span className={item.ok ? 'text-ok' : 'text-bad'}>{item.ok ? '✓' : '✗'}</span>
          <span className="font-mono text-xs text-ink">{item.tool}</span>
          {summary && <span className="min-w-0 truncate font-mono text-xs text-muted">{summary}</span>}
        </summary>
        <pre className="code mt-1 ml-8 whitespace-pre-wrap break-all">{JSON.stringify(item.args, null, 2)}</pre>
      </details>
    </li>
  )
}

function FindingStep({ item: { finding } }: { item: Extract<LaneItem, { kind: 'finding' }> }) {
  if (finding.status === 'failed') {
    return (
      <li className="step-in rounded-md border border-bad/40 bg-bad/10 p-3 text-bad">
        Worker failed: {finding.error}
      </li>
    )
  }
  return (
    <li className="step-in rounded-md border border-gold/40 bg-gold/5 p-3">
      <div className="mb-1 flex justify-between text-xs text-muted">
        <span>{finding.round > 0 ? `Follow-up finding (round ${finding.round})` : 'Finding'}</span>
        <span>confidence {percent(finding.confidence)}</span>
      </div>
      <p className="leading-relaxed">{finding.claim}</p>
      <p className="mt-1 text-xs text-muted">{finding.evidence.length} pieces of evidence</p>
    </li>
  )
}

function JudgeDetail({ rounds }: { rounds: JudgeRound[] }) {
  if (rounds.length === 0) return muted('Waits for every worker, then re-runs each cited query to check it.')
  return (
    <div className="space-y-4">
      {rounds.map((round) => {
        const rejected = round.checks.filter((c) => !c.verified)
        const accepted = round.verdict.decision === 'accept'
        return (
          <div key={round.id} className="step-in space-y-2">
            <div className="flex items-center justify-between">
              <h4 className="card-title mb-0">Round {round.round}</h4>
              <span className={`text-xs font-medium ${accepted ? 'text-ok' : 'text-signal'}`}>
                {accepted ? 'accepted' : 'sent back for more evidence'}
              </span>
            </div>
            <p className="text-xs text-muted">
              {verifiedCount(round.checks)} pieces of evidence verified by re-running the query
            </p>
            <p className="leading-relaxed">{round.verdict.assessment}</p>
            {round.verdict.follow_ups.length > 0 && (
              <ul className="space-y-1">
                {round.verdict.follow_ups.map((task) => (
                  <li key={`${task.worker}:${task.objective}`} className="text-signal">
                    Back to {AGENT_NAMES[task.worker]}: <span className="text-ink">{task.objective}</span>
                  </li>
                ))}
              </ul>
            )}
            {rejected.length > 0 && (
              <ul className="space-y-1 text-xs">
                {rejected.map((c) => (
                  <li key={`${c.worker}:${c.evidence.query}:${c.evidence.snippet}`} className="text-bad">
                    ✗ {AGENT_NAMES[c.worker]}, <span className="font-mono">{c.evidence.tool}</span>:{' '}
                    <span className="text-ink/80">{c.reason}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )
      })}
    </div>
  )
}

function ReporterDetail({ timeline }: { timeline: Timeline }) {
  const report = timeline.report
  if (!report) return muted('Writes the report from the evidence the Judge accepted.')
  return (
    <p className="step-in leading-relaxed">
      Root cause <span className="font-medium text-gold">{report.root_cause_service}</span> ({report.category}),
      confidence {percent(report.confidence)}. The full report, with the fix and the evidence, is on the right.
    </p>
  )
}
