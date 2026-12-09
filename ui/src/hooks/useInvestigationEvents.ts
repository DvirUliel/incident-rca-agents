import { useEffect, useReducer } from 'react'
import { investigator } from '../api/client'
import { FINISHED, type EventType, type InvestigationEvent, type TimelineItem } from '../api/types'

export type Connection = 'connecting' | 'open' | 'reconnecting' | 'closed'

type State = { items: TimelineItem[]; connection: Connection }
type Action = { kind: 'event'; item: TimelineItem } | { kind: 'connection'; connection: Connection }

const EVENT_TYPES: readonly EventType[] = [
  'status',
  'planner.hypotheses',
  'worker.tool_call',
  'worker.finding',
  'judge.verdict',
  'report',
]

function reducer(state: State, action: Action): State {
  if (action.kind === 'connection') return { ...state, connection: action.connection }
  // Ids only grow. An older id means an event we already have, so it's skipped.
  const last = state.items.at(-1)
  if (last && action.item.id <= last.id) return state
  return { ...state, items: [...state.items, action.item] }
}

/**
 * The live timeline of one investigation, over Server-Sent Events.
 *
 * The browser's EventSource reconnects by itself and sends Last-Event-ID, and the server
 * continues after that event. EventSource would also reconnect after the server ends the
 * stream, so we close it ourselves once the final status arrives.
 * Render the component that uses this with `key={id}`, so a new id starts from empty state.
 */
export function useInvestigationEvents(id: string): State {
  const [state, dispatch] = useReducer(reducer, { items: [], connection: 'connecting' })

  useEffect(() => {
    const source = new EventSource(investigator.eventsUrl(id))
    const onMessage = (message: MessageEvent<string>) => {
      const event = JSON.parse(message.data) as InvestigationEvent
      dispatch({ kind: 'event', item: { ...event, id: Number(message.lastEventId) } })
      if (event.type === 'status' && FINISHED.has(event.status)) {
        source.close()
        dispatch({ kind: 'connection', connection: 'closed' })
      }
    }
    for (const type of EVENT_TYPES) source.addEventListener(type, onMessage)
    source.onopen = () => dispatch({ kind: 'connection', connection: 'open' })
    source.onerror = () => {
      // CONNECTING means the browser is retrying; CLOSED means it gave up (e.g. a 404).
      const connection = source.readyState === EventSource.CLOSED ? 'closed' : 'reconnecting'
      dispatch({ kind: 'connection', connection })
    }
    return () => source.close()
  }, [id])

  return state
}
