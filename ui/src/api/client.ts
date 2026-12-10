import type {
  CreateInvestigation,
  InvestigationDetail,
  InvestigationSummary,
  LabScenario,
  LabStatus,
} from './types'

/** A non-2xx response, with FastAPI's `detail` turned into one readable message. */
export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

type ValidationDetail = { loc: (string | number)[]; msg: string }[]

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: string | ValidationDetail }
    if (typeof body.detail === 'string') return body.detail
    if (Array.isArray(body.detail)) {
      return body.detail.map((d) => `${d.loc.at(-1)}: ${d.msg}`).join('; ')
    }
  } catch {
    // Not JSON (a proxy error page, say): fall back to the status text.
  }
  return response.statusText || `HTTP ${response.status}`
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { 'content-type': 'application/json', ...init.headers },
  })
  if (!response.ok) throw new ApiError(response.status, await errorMessage(response))
  return (await response.json()) as T
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
}

// The dev server proxies /api to the investigator and /lab to the lab API (vite.config.ts).
export const investigator = {
  create: (body: CreateInvestigation) => post<InvestigationSummary>('/api/investigations', body),
  get: (id: string) => request<InvestigationDetail>(`/api/investigations/${id}`),
  list: (limit = 20) => request<InvestigationSummary[]>(`/api/investigations?limit=${limit}`),
  eventsUrl: (id: string) => `/api/investigations/${id}/events`,
}

export const lab = {
  scenarios: () => request<LabScenario[]>('/lab/scenarios'),
  status: () => request<LabStatus>('/lab/status'),
  inject: (scenario: string) => post<LabStatus>('/lab/inject', { scenario }),
  reset: () => post<LabStatus>('/lab/reset'),
}
