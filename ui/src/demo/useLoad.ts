import { useEffect, useState } from 'react'

export type Loaded<T> = { data: T | null; error: string | null }

/** Runs a load when `key` changes and keeps the latest result. */
export function useLoad<T>(key: string, load: () => Promise<T>): Loaded<T> {
  const [state, setState] = useState<Loaded<T> & { key: string | null }>({ key: null, data: null, error: null })

  useEffect(() => {
    let current = true
    load()
      .then((data) => current && setState({ key, data, error: null }))
      .catch((e: unknown) => current && setState({ key, data: null, error: e instanceof Error ? e.message : String(e) }))
    return () => {
      current = false
    }
    // `load` is a new function every render; `key` says when it asks for something else.
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps

  // Until the new key's result arrives, show nothing rather than the previous key's data.
  return state.key === key ? state : { data: null, error: null }
}
