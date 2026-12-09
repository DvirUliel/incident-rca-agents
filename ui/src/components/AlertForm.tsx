import { useState, type FormEvent } from 'react'
import { investigator } from '../api/client'

type Props = {
  alert: string
  onAlertChange: (alert: string) => void
  onStarted: (id: string) => void
}

export function AlertForm({ alert, onAlertChange, onStarted }: Props) {
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setSubmitting(true)
    setError(null)
    try {
      const created = await investigator.create({ alert })
      onStarted(created.id)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form onSubmit={submit} aria-label="New investigation" className="space-y-2 text-sm">
      <h2 className="section-title">Alert</h2>
      <textarea
        aria-label="Alert"
        className="input h-24 resize-none"
        placeholder="High 5xx error rate on gateway POST /checkout"
        value={alert}
        onChange={(e) => onAlertChange(e.target.value)}
        maxLength={1000}
      />
      <button type="submit" className="button-primary w-full" disabled={!alert.trim() || submitting}>
        {submitting ? 'Starting…' : 'Investigate'}
      </button>
      {error && <p className="text-xs text-bad">{error}</p>}
    </form>
  )
}
