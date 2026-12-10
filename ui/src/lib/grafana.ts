import type { Evidence } from '../api/types'

const GRAFANA_URL = import.meta.env.VITE_GRAFANA_URL ?? 'http://localhost:3000'

// Which Grafana data source can replay a tool's query. Uids from infra/grafana/provisioning.
const DATASOURCES: Record<string, { uid: string; type: string }> = {
  loki_query: { uid: 'loki', type: 'loki' },
  prom_query_range: { uid: 'prometheus', type: 'prometheus' },
}

const BEFORE_MS = 30 * 60_000
const AFTER_MS = 10 * 60_000

/**
 * A Grafana Explore link that runs the cited query around the alert, so a human can check
 * the evidence. Null for tools Grafana can't replay (the deploy log).
 */
export function exploreUrl(evidence: Evidence, firedAt: string): string | null {
  const datasource = DATASOURCES[evidence.tool]
  if (!datasource) return null
  const fired = new Date(firedAt).getTime()
  const panes = {
    a: {
      datasource: datasource.uid,
      queries: [{ refId: 'A', expr: evidence.query, datasource }],
      range: { from: String(fired - BEFORE_MS), to: String(fired + AFTER_MS) },
    },
  }
  const params = new URLSearchParams({ schemaVersion: '1', orgId: '1', panes: JSON.stringify(panes) })
  return `${GRAFANA_URL}/explore?${params}`
}
