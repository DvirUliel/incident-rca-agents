import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { DEPLOY_EVIDENCE, FIRED_AT, LOG_EVIDENCE, REPORT, check } from '../test/fixtures'
import { ReportPanel } from './ReportPanel'

describe('ReportPanel', () => {
  it('shows the root cause, the fix and each piece of evidence with its check', async () => {
    const user = userEvent.setup()
    render(
      <ReportPanel
        report={REPORT}
        checks={[check(LOG_EVIDENCE, true), check(DEPLOY_EVIDENCE, false)]}
        firedAt={FIRED_AT}
        status="succeeded"
      />,
    )

    expect(screen.getByText('payments', { selector: 'p' })).toBeInTheDocument()
    expect(screen.getByText('code_change')).toBeInTheDocument()
    expect(screen.getByText('confidence 88%')).toBeInTheDocument()
    expect(screen.getByText('Roll back payments to 1.3.2')).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: 'Evidence 2' }))
    const [logs, deploy] = screen.getAllByRole('listitem')
    expect(within(logs!).getByText('✓ verified')).toBeInTheDocument()
    expect(within(deploy!).getByText('✗ not verified')).toBeInTheDocument()
  })

  it('links log and metric evidence to Grafana, around the alert time', async () => {
    const user = userEvent.setup()
    render(<ReportPanel report={REPORT} checks={[]} firedAt={FIRED_AT} status="succeeded" />)
    await user.click(screen.getByRole('tab', { name: 'Evidence 2' }))

    const links = screen.getAllByRole('link', { name: /Open in Grafana/ })
    expect(links).toHaveLength(1) // The deploy log has no Grafana view.
    const url = new URL(links[0]!.getAttribute('href')!)
    const panes = JSON.parse(url.searchParams.get('panes')!)
    expect(panes.a.queries[0].expr).toBe(LOG_EVIDENCE.query)
    expect(Number(panes.a.range.from)).toBeLessThan(Date.parse(FIRED_AT))
  })

  it('says why there is no report', () => {
    render(<ReportPanel report={null} checks={[]} firedAt={null} status="failed" />)

    expect(screen.getByText(/the investigation failed/)).toBeInTheDocument()
  })
})
