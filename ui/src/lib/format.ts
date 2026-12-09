export const percent = (value: number) => `${Math.round(value * 100)}%`

export const usd = (value: number | null) => (value === null ? '–' : `$${value.toFixed(3)}`)

export const seconds = (value: number) =>
  value < 60 ? `${value.toFixed(1)}s` : `${Math.floor(value / 60)}m ${Math.round(value % 60)}s`

export const clock = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })

export const thousands = (value: number) => (value < 1000 ? String(value) : `${(value / 1000).toFixed(1)}k`)

/** A running clock: 0:07, 1:24. */
export const elapsed = (ms: number) => {
  const total = Math.max(0, Math.floor(ms / 1000))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}
