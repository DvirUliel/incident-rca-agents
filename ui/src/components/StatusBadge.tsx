import type { Status } from '../api/types'

const STYLES: Record<Status, string> = {
  queued: 'bg-line text-muted',
  running: 'bg-gold/15 text-gold animate-pulse motion-reduce:animate-none',
  succeeded: 'bg-ok/15 text-ok',
  failed: 'bg-bad/15 text-bad',
}

export function StatusBadge({ status }: { status: Status }) {
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${STYLES[status]}`}>{status}</span>
}
