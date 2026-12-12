import { useMemo, type ReactNode } from 'react'
import type { InvestigationResult, RCAReport } from '../api/types'
import { useMediaQuery } from '../hooks/useMediaQuery'
import { buildFlow, type AgentId, type Shape } from '../lib/flow'
import type { Timeline } from '../lib/timeline'
import { AgentDetail } from './AgentDetail'
import { FlowGraph } from './FlowGraph'
import { ReportPanel } from './ReportPanel'
import { RunFooter } from './RunFooter'
import { StatusBadge } from './StatusBadge'

type Props = {
  title: string
  timeline: Timeline
  shape?: Shape
  // Buttons and clocks for the header; they differ between a live run and a recording.
  controls?: ReactNode
  // The report to show when the timeline has none yet (a finished run loaded from its record).
  report?: RCAReport | null
  // Links evidence to Grafana from this time. Null where there's no Grafana (the public demo).
  grafanaFrom: string | null
  result: InvestigationResult | null
  picked: AgentId | null
  onPick: (agent: AgentId) => void
}

/** One run on screen: the agent diagram, the chosen agent's details, the report and the totals. */
export function RunView({ title, timeline, shape, controls, report, grafanaFrom, result, picked, onPick }: Props) {
  const flow = useMemo(() => buildFlow(timeline, shape), [timeline, shape])
  const checks = useMemo(() => timeline.judgeRounds.flatMap((r) => r.checks), [timeline])
  // The panel follows the busy agent until you pick one yourself.
  const selected = picked ?? flow.focus
  // The full diagram needs 40rem; a phone gets the small boxes and reads the details below.
  const narrow = useMediaQuery('(max-width: 47.99rem)')

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[minmax(0,1fr)_26rem]">
        <section className="flex min-h-0 min-w-0 flex-col">
          <header className="flex items-start justify-between gap-4 px-6 pt-6 max-lg:flex-wrap">
            <h2 className="font-display text-2xl text-ink">{title}</h2>
            <div className="flex flex-wrap items-center gap-3 max-lg:w-full lg:shrink-0">
              {controls}
              {timeline.status && <StatusBadge status={timeline.status} />}
            </div>
          </header>
          {timeline.error && (
            <p role="alert" className="mx-6 mt-3 rounded-md border border-bad/40 bg-bad/10 p-3 text-sm text-bad">
              {timeline.error}
            </p>
          )}
          <div className="px-6 py-4">
            {/* The diagram keeps its shape, so on a wide screen it would also grow tall and push the
                agent's details below the fold. Capping its width keeps its height under 40% of the window. */}
            <div className="mx-auto max-w-[calc(40vh*2.5)]">
              <FlowGraph flow={flow} timeline={timeline} selected={selected} onSelect={onPick} compact={narrow} />
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto border-t border-line">
            <AgentDetail key={selected} agent={selected} flow={flow} timeline={timeline} />
          </div>
        </section>
        <aside className="flex min-h-0 min-w-0 flex-col border-line lg:border-l">
          <ReportPanel
            report={timeline.report ?? report ?? null}
            checks={checks}
            firedAt={grafanaFrom}
            status={timeline.status}
          />
        </aside>
      </div>
      <RunFooter result={result} />
    </div>
  )
}
