import { describe, expect, it } from 'vitest'
import { href, parseRoute, type Route } from './route'

describe('demo routes', () => {
  it.each<Route>([
    { page: 'home' },
    { page: 'incidents' },
    { page: 'results' },
    { page: 'incident', study: 'study3', scenario: 'postgres-down', attempt: 2 },
    { page: 'run', id: 'study2-provider-errors-in-noise-single_agent-1' },
  ])('reads back the link it makes: %o', (route) => {
    expect(parseRoute(href(route))).toEqual(route)
  })

  it('sends anything it does not know to the overview', () => {
    expect(parseRoute('')).toEqual({ page: 'home' })
    expect(parseRoute('#/incident/study3/postgres-down/two')).toEqual({ page: 'home' })
    expect(parseRoute('#/nothing/here')).toEqual({ page: 'home' })
  })
})
