import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import type { LabScenario, LabStatus } from './api/types'
import { FakeEventSource } from './test/fakeEventSource'
import { DETAIL, ID, RUN } from './test/fixtures'

const SCENARIO: LabScenario = {
  name: 'bad-deploy-payments',
  fault: 'payments 1.4.0 makes `currency` required',
  alert: 'High 5xx error rate on gateway POST /checkout',
  warmup_seconds: 45,
}
const HEALTHY: LabStatus = { injected: null, injected_at: null, services: [] }

type Route = (init: RequestInit | undefined) => Response
let routes: Record<string, Route>
let requests: { method: string; path: string; body: unknown }[]

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

beforeEach(() => {
  FakeEventSource.instances = []
  vi.stubGlobal('EventSource', FakeEventSource)
  requests = []
  routes = {
    'GET /lab/scenarios': () => json([SCENARIO]),
    'GET /lab/status': () => json(HEALTHY),
    'POST /lab/inject': () => json({ ...HEALTHY, injected: SCENARIO.name, injected_at: new Date().toISOString() }),
    'GET /api/investigations?limit=20': () => json([]),
    'POST /api/investigations': () => json({ ...DETAIL, status: 'queued' }, 202),
    [`GET /api/investigations/${ID}`]: () => json(DETAIL),
  }
  vi.stubGlobal(
    'fetch',
    vi.fn(async (path: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      requests.push({ method, path, body: init?.body ? JSON.parse(String(init.body)) : undefined })
      const route = routes[`${method} ${path}`]
      if (!route) throw new TypeError(`no route for ${method} ${path}`)
      return route(init)
    }),
  )
})
afterEach(() => vi.unstubAllGlobals())

describe('App', () => {
  it('injects a scenario, investigates its alert and shows the live run and the report', async () => {
    const user = userEvent.setup()
    render(<App />)

    await user.selectOptions(await screen.findByRole('combobox'), SCENARIO.name)
    expect(screen.getByRole('textbox', { name: 'Alert' })).toHaveValue(SCENARIO.alert)

    await user.click(screen.getByRole('button', { name: 'Inject' }))
    expect(await screen.findByText(/bad-deploy-payments injected/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Inject' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Investigate' }))
    expect(requests).toContainEqual({ method: 'POST', path: '/api/investigations', body: { alert: SCENARIO.alert } })

    act(() => FakeEventSource.latest().emitAll(RUN.slice(0, 3)))
    // The details follow the busy agent: first the Planner's plan and the tasks it sent.
    const planner = screen.getByRole('region', { name: 'Planner details' })
    expect(within(planner).getByText(/bad deploy/)).toBeInTheDocument()
    expect(within(planner).getByText(/Find payments errors/)).toBeInTheDocument()

    act(() => FakeEventSource.latest().emitAll(RUN.slice(3, 4), 4))
    const logs = screen.getByRole('region', { name: 'Logs details' })
    expect(within(logs).getByText('Find payments errors')).toBeInTheDocument()
    expect(within(logs).getByText('loki_query')).toBeInTheDocument()

    act(() => FakeEventSource.latest().emitAll(RUN.slice(4), 5))
    const report = await screen.findByRole('article', { name: 'Report' })
    expect(within(report).getByText('Roll back payments to 1.3.2')).toBeInTheDocument()
    expect(await screen.findByText('cost $0.059')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /^Judge,\s*Round 1: 1\/2, accepted/ }))
    const judge = screen.getByRole('region', { name: 'Judge details' })
    expect(within(judge).getByText('1/2 pieces of evidence verified by re-running the query')).toBeInTheDocument()
  })

  it('replays a finished run from the start', async () => {
    const user = userEvent.setup()
    render(<App />)
    await user.type(screen.getByRole('textbox', { name: 'Alert' }), 'x')
    await user.click(screen.getByRole('button', { name: 'Investigate' }))
    act(() => FakeEventSource.latest().emitAll(RUN))
    expect(await screen.findByRole('article', { name: 'Report' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Replay' }))

    // Back to the beginning: no report yet, and the button now stops the replay.
    expect(screen.queryByRole('article', { name: 'Report' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Pause' }))
    expect(screen.getByRole('button', { name: 'Resume' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '0.5×' }))
    expect(screen.getByRole('button', { name: '0.5×' })).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByRole('button', { name: 'Stop replay' }))
    expect(screen.getByRole('article', { name: 'Report' })).toBeInTheDocument()
  })

  it('reminds you to reset the sandbox when your run finishes', async () => {
    const warmedUp = new Date(Date.now() - 120_000).toISOString()
    routes['GET /lab/status'] = () => json({ ...HEALTHY, injected: SCENARIO.name, injected_at: warmedUp })
    const user = userEvent.setup()
    render(<App />)
    expect(await screen.findByText('Symptoms should be visible. Investigate now.')).toBeInTheDocument()

    // The page loaded with a fault already injected, so its alert is filled in again.
    expect(await screen.findByRole('textbox', { name: 'Alert' })).toHaveValue(SCENARIO.alert)
    await user.click(screen.getByRole('button', { name: 'Investigate' }))
    act(() => FakeEventSource.latest().emitAll(RUN))

    expect(await screen.findByText('Done investigating? Reset the sandbox.')).toBeInTheDocument()
  })

  it('still lets you paste an alert when the lab API is not running', async () => {
    routes['GET /lab/scenarios'] = () => {
      throw new TypeError('connection refused')
    }
    routes['GET /lab/status'] = () => {
      throw new TypeError('connection refused')
    }
    render(<App />)

    expect(await screen.findByText(/lab API isn't running/)).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Alert' })).toBeEnabled()
  })

  it('shows the API validation message when an investigation is refused', async () => {
    routes['POST /api/investigations'] = () =>
      json({ detail: [{ loc: ['body', 'alert'], msg: 'Value error, alert must not be blank' }] }, 422)
    const user = userEvent.setup()
    render(<App />)

    await user.type(screen.getByRole('textbox', { name: 'Alert' }), 'x')
    await user.click(screen.getByRole('button', { name: 'Investigate' }))

    expect(await screen.findByText('alert: Value error, alert must not be blank')).toBeInTheDocument()
  })
})
