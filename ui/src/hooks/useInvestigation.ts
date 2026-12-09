import { useEffect, useState } from 'react'
import { investigator } from '../api/client'
import type { InvestigationDetail } from '../api/types'

/** The investigation's record. Fetched again when `finished` turns true, for the result. */
export function useInvestigation(id: string, finished: boolean): InvestigationDetail | null {
  const [detail, setDetail] = useState<InvestigationDetail | null>(null)

  useEffect(() => {
    let current = true
    investigator
      .get(id)
      .then((d) => current && setDetail(d))
      .catch(() => {
        // The event stream shows the same failure; nothing more to show here.
      })
    return () => {
      current = false
    }
  }, [id, finished])

  return detail
}
