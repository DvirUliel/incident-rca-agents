import type { InvestigationEvent } from '../api/types'

type Listener = (message: MessageEvent<string>) => void

/** Stands in for the browser's EventSource. Tests push events with `emit`. */
export class FakeEventSource {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSED = 2
  static instances: FakeEventSource[] = []

  readonly url: string
  readyState = FakeEventSource.CONNECTING
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  private listeners = new Map<string, Listener[]>()

  constructor(url: string) {
    this.url = url
    FakeEventSource.instances.push(this)
  }

  static latest(): FakeEventSource {
    const source = FakeEventSource.instances.at(-1)
    if (!source) throw new Error('no EventSource was opened')
    return source
  }

  addEventListener(type: string, listener: Listener) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener])
  }

  close() {
    this.readyState = FakeEventSource.CLOSED
  }

  open() {
    this.readyState = FakeEventSource.OPEN
    this.onopen?.()
  }

  drop() {
    this.readyState = FakeEventSource.CONNECTING
    this.onerror?.()
  }

  emit(id: number, event: InvestigationEvent) {
    if (this.readyState === FakeEventSource.CLOSED) return
    const message = new MessageEvent(event.type, { data: JSON.stringify(event), lastEventId: String(id) })
    for (const listener of this.listeners.get(event.type) ?? []) listener(message)
  }

  emitAll(events: InvestigationEvent[], firstId = 1) {
    events.forEach((event, i) => this.emit(firstId + i, event))
  }
}
