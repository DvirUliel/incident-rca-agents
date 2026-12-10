import type {
  Evidence,
  EvidenceCheck,
  Finding,
  InvestigationDetail,
  InvestigationEvent,
  RCAReport,
} from '../api/types'

export const ID = '7d3c1f8e-0000-4000-8000-000000000001'
export const FIRED_AT = '2026-12-09T10:00:00Z'

export const LOG_EVIDENCE: Evidence = {
  tool: 'loki_query',
  query: '{service="payments"} |= "error"',
  snippet: "AttributeError: 'NoneType' object has no attribute 'upper'",
}
export const DEPLOY_EVIDENCE: Evidence = {
  tool: 'list_deploys',
  query: 'payments',
  snippet: 'payments 1.4.0 deployed 09:52',
}

export function finding(overrides: Partial<Finding> = {}): Finding {
  return {
    worker: 'logs',
    status: 'ok',
    round: 0,
    claim: 'payments raises AttributeError on charges without a currency',
    confidence: 0.9,
    evidence: [LOG_EVIDENCE],
    error: null,
    tool_calls: 2,
    calls: [],
    ...overrides,
  }
}

export function check(evidence: Evidence, verified: boolean): EvidenceCheck {
  return { worker: 'logs', round: 0, evidence, verified, reason: verified ? 'found' : 'not in the result' }
}

export const REPORT: RCAReport = {
  root_cause_service: 'payments',
  category: 'code_change',
  summary: 'payments 1.4.0 made currency required, so charges without one fail.',
  timeline: [{ time: '09:52', event: 'payments 1.4.0 deployed' }],
  evidence: [LOG_EVIDENCE, DEPLOY_EVIDENCE],
  confidence: 0.88,
  suggested_fix: 'Roll back payments to 1.3.2',
}

/** A whole successful run, in the order the server sends it. */
export const RUN: InvestigationEvent[] = [
  { type: 'status', status: 'queued', error: null },
  { type: 'status', status: 'running', error: null },
  {
    type: 'planner.hypotheses',
    hypotheses: [{ service: 'payments', description: 'bad deploy' }],
    tasks: [
      { worker: 'logs', objective: 'Find payments errors' },
      { worker: 'metrics', objective: 'Compare 5xx rates by service' },
      { worker: 'deploy', objective: 'List deploys in the last hour' },
    ],
  },
  { type: 'worker.tool_call', worker: 'logs', tool: 'loki_query', args: { logql: LOG_EVIDENCE.query }, ok: true },
  { type: 'worker.tool_call', worker: 'deploy', tool: 'list_deploys', args: {}, ok: true },
  { type: 'worker.finding', finding: finding() },
  { type: 'worker.finding', finding: finding({ worker: 'deploy', claim: 'payments 1.4.0 shipped 8 minutes earlier' }) },
  {
    type: 'judge.verdict',
    verdict: { decision: 'accept', assessment: 'Logs and deploy agree.', follow_ups: [] },
    evidence_checks: [check(LOG_EVIDENCE, true), check(DEPLOY_EVIDENCE, false)],
  },
  { type: 'report', report: REPORT },
  { type: 'status', status: 'succeeded', error: null },
]

export const DETAIL: InvestigationDetail = {
  id: ID,
  alert: 'High 5xx error rate on gateway POST /checkout',
  status: 'succeeded',
  fired_at: FIRED_AT,
  created_at: FIRED_AT,
  started_at: FIRED_AT,
  finished_at: FIRED_AT,
  root_cause_service: 'payments',
  category: 'code_change',
  confidence: 0.88,
  cost_usd: 0.059,
  error: null,
  result: {
    alert: 'High 5xx error rate on gateway POST /checkout',
    fired_at: FIRED_AT,
    started_at: FIRED_AT,
    report: REPORT,
    hypotheses: [],
    findings: [],
    evidence_checks: [],
    verdict: null,
    judge_rounds: 1,
    usage: [
      { node: 'planner', model: 'sonnet', input_tokens: 1200, output_tokens: 300 },
      { node: 'judge', model: 'sonnet', input_tokens: 800, output_tokens: 200 },
    ],
    cost_usd: 0.059,
    duration_s: 60.6,
  },
}
