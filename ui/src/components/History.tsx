import { useEffect, useState } from 'react'
import { investigator } from '../api/client'
import type { InvestigationSummary } from '../api/types'
import { clock } from '../lib/format'
import { StatusBadge } from './StatusBadge'

type Props = {
  version: number // Bumped by the parent when the list should be fetched again.
  selectedId: string | null
  onSelect: (id: string) => void
}

export function History({ version, selectedId, onSelect }: Props) {
  const [items, setItems] = useState<InvestigationSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let current = true
    investigator
      .list()
      .then((loaded) => {
        if (!current) return
        setItems(loaded)
        setError(null)
      })
      .catch(() => current && setError("The investigator API isn't reachable on :8000."))
    return () => {
      current = false
    }
  }, [version])

  return (
    <section aria-label="History" className="space-y-2 text-sm">
      <h2 className="section-title">History</h2>
      {error && <p className="text-xs text-bad">{error}</p>}
      {items?.length === 0 && <p className="text-xs text-muted">No investigations yet.</p>}
      <ul className="space-y-1">
        {items?.map((item) => (
          <li key={item.id}>
            <button
              onClick={() => onSelect(item.id)}
              aria-current={item.id === selectedId}
              className="w-full rounded-md border border-transparent p-2 text-left hover:bg-canvas aria-[current=true]:border-line aria-[current=true]:bg-canvas"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs text-muted">{clock(item.created_at)}</span>
                <StatusBadge status={item.status} />
              </div>
              <p className="truncate text-ink">{item.alert}</p>
              {item.root_cause_service && (
                <p className="flex gap-2 text-xs text-muted">
                  <span className="font-medium text-ink">{item.root_cause_service}</span>
                  <span>{item.category}</span>
                </p>
              )}
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
