import { useState } from 'react'
import type { Evidence, EvidenceCheck, RCAReport, Status } from '../api/types'
import { percent } from '../lib/format'
import { exploreUrl } from '../lib/grafana'

type Props = {
  report: RCAReport | null
  checks: EvidenceCheck[]
  firedAt: string | null
  status: Status | null
}

type Tab = 'summary' | 'timeline' | 'evidence'

/** The RCA report in three tabs, so each part fits the column without scrolling the page. */
export function ReportPanel({ report, checks, firedAt, status }: Props) {
  const [tab, setTab] = useState<Tab>('summary')
  if (!report) {
    return (
      <div className="p-6 text-sm text-muted">
        {status === 'failed'
          ? 'No report: the investigation failed.'
          : 'The root-cause report appears here when the investigation finishes.'}
      </div>
    )
  }
  const tabs: { id: Tab; label: string }[] = [
    { id: 'summary', label: 'Summary' },
    { id: 'timeline', label: `Timeline ${report.timeline.length}` },
    { id: 'evidence', label: `Evidence ${report.evidence.length}` },
  ]
  return (
    <article aria-label="Report" className="flex min-h-0 flex-1 flex-col text-sm">
      <div role="tablist" aria-label="Report sections" className="flex gap-1 border-b border-line px-4 pt-4">
        {tabs.map((t) => (
          <button
            key={t.id}
            role="tab"
            id={`report-tab-${t.id}`}
            aria-selected={tab === t.id}
            aria-controls="report-tabpanel"
            onClick={() => setTab(t.id)}
            className="-mb-px border-b-2 border-transparent px-3 pb-2 text-sm text-muted hover:text-ink aria-selected:border-gold aria-selected:text-ink"
          >
            {t.label}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id="report-tabpanel"
        aria-labelledby={`report-tab-${tab}`}
        className="min-h-0 flex-1 overflow-y-auto p-6"
      >
        {tab === 'summary' && <Summary report={report} />}
        {tab === 'timeline' && <Timeline report={report} />}
        {tab === 'evidence' && <EvidenceList report={report} checks={checks} firedAt={firedAt} />}
      </div>
    </article>
  )
}

function Summary({ report }: { report: RCAReport }) {
  return (
    <div className="space-y-5">
      <header className="space-y-2">
        <h2 className="text-xs text-muted">Root cause</h2>
        <p className="font-display text-3xl text-gold">{report.root_cause_service}</p>
        <div className="flex items-center gap-3">
          <span className="rounded bg-gold/15 px-2 py-0.5 text-xs text-gold">{report.category}</span>
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-line" aria-hidden="true">
            <div className="h-full rounded-full bg-gold" style={{ width: percent(report.confidence) }} />
          </div>
          <span className="text-xs tabular-nums text-muted">confidence {percent(report.confidence)}</span>
        </div>
      </header>
      <p className="leading-relaxed">{report.summary}</p>
      <section className="rounded-md border border-ok/35 bg-ok/10 p-3">
        <h3 className="card-title text-ok">Suggested fix</h3>
        <p className="leading-relaxed">{report.suggested_fix}</p>
      </section>
    </div>
  )
}

function Timeline({ report }: { report: RCAReport }) {
  if (report.timeline.length === 0) return <p className="text-muted">The report has no timeline.</p>
  return (
    <ol className="relative space-y-4 border-l border-line pl-5">
      {report.timeline.map((entry) => (
        <li key={`${entry.time}:${entry.event}`} className="relative">
          <span aria-hidden="true" className="absolute top-1.5 -left-[1.4rem] h-2 w-2 rounded-full bg-gold" />
          <p className="font-mono text-xs text-muted">{entry.time}</p>
          <p className="leading-relaxed">{entry.event}</p>
        </li>
      ))}
    </ol>
  )
}

function EvidenceList({ report, checks, firedAt }: { report: RCAReport; checks: EvidenceCheck[]; firedAt: string | null }) {
  return (
    <ul className="space-y-1.5">
      {report.evidence.map((evidence) => (
        <EvidenceItem
          key={`${evidence.tool}:${evidence.query}:${evidence.snippet}`}
          evidence={evidence}
          check={findCheck(checks, evidence)}
          firedAt={firedAt}
        />
      ))}
    </ul>
  )
}

function EvidenceItem({
  evidence,
  check,
  firedAt,
}: {
  evidence: Evidence
  check: EvidenceCheck | undefined
  firedAt: string | null
}) {
  const link = firedAt ? exploreUrl(evidence, firedAt) : null
  return (
    <li className="rounded-md border border-line">
      <details>
        <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-xs">
          {check ? (
            <span
              className={check.verified ? 'text-ok' : 'text-bad'}
              title={check.verified ? 'Verified by the Judge' : 'Not verified by the Judge'}
            >
              {check.verified ? '✓ verified' : '✗ not verified'}
            </span>
          ) : (
            <span className="text-muted">not checked</span>
          )}
          <span className="font-mono text-ink">{evidence.tool}</span>
          <span className="min-w-0 flex-1 truncate font-mono text-muted">{evidence.query}</span>
        </summary>
        <div className="space-y-2 border-t border-line p-3">
          <pre className="code whitespace-pre-wrap break-all">{evidence.query}</pre>
          <pre className="code whitespace-pre-wrap break-all text-ink">{evidence.snippet}</pre>
          {check && !check.verified && <p className="text-xs text-bad">Judge: {check.reason}</p>}
          {link && (
            <a href={link} target="_blank" rel="noreferrer" className="inline-block text-xs text-gold hover:underline">
              Open in Grafana ↗
            </a>
          )}
        </div>
      </details>
    </li>
  )
}

// The Reporter cites evidence the workers gathered, so it matches one the Judge re-ran.
function findCheck(checks: EvidenceCheck[], evidence: Evidence): EvidenceCheck | undefined {
  return checks.find(
    (c) =>
      c.evidence.tool === evidence.tool &&
      c.evidence.query === evidence.query &&
      c.evidence.snippet === evidence.snippet,
  )
}
