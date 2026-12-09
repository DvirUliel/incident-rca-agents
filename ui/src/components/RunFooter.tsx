import type { InvestigationDetail } from '../api/types'
import { seconds, thousands, usd } from '../lib/format'

export function RunFooter({ detail }: { detail: InvestigationDetail | null }) {
  const result = detail?.result
  if (!result) {
    return (
      <footer className="footer">
        <span className="text-muted">Tokens, cost and duration appear when the run finishes.</span>
      </footer>
    )
  }
  const input = result.usage.reduce((sum, call) => sum + call.input_tokens, 0)
  const output = result.usage.reduce((sum, call) => sum + call.output_tokens, 0)
  return (
    <footer className="footer" aria-label="Run totals">
      <span>
        tokens {thousands(input)} in / {thousands(output)} out
      </span>
      <span>{result.usage.length} model calls</span>
      <span>judge rounds {result.judge_rounds}</span>
      <span>cost {usd(result.cost_usd)}</span>
      <span>duration {seconds(result.duration_s)}</span>
    </footer>
  )
}
