import { useEffect, useState } from 'react'

// Routes live in the URL hash, so links can be shared and a static host needs no rewrite rules.
export type Route =
  | { page: 'home' }
  | { page: 'incidents' }
  | { page: 'results' }
  | { page: 'incident'; study: string; scenario: string; attempt: number }
  | { page: 'run'; id: string }

export function parseRoute(hash: string): Route {
  const parts = hash.replace(/^#\/?/, '').split('/').map(decodeURIComponent)
  if (parts[0] === 'incident' && parts.length === 4) {
    const attempt = Number(parts[3])
    if (Number.isInteger(attempt)) return { page: 'incident', study: parts[1]!, scenario: parts[2]!, attempt }
  }
  if (parts[0] === 'run' && parts.length === 2) return { page: 'run', id: parts[1]! }
  if ((parts[0] === 'incidents' || parts[0] === 'results') && parts.length === 1) return { page: parts[0] }
  return { page: 'home' }
}

export function href(route: Route): string {
  if (route.page === 'incident') {
    return `#/incident/${route.study}/${encodeURIComponent(route.scenario)}/${route.attempt}`
  }
  if (route.page === 'run') return `#/run/${encodeURIComponent(route.id)}`
  if (route.page === 'incidents' || route.page === 'results') return `#/${route.page}`
  return '#/'
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseRoute(window.location.hash))
  useEffect(() => {
    const onChange = () => {
      setRoute(parseRoute(window.location.hash))
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return route
}
