import { useCallback, useState } from 'react'
import { AlertForm } from './components/AlertForm'
import { History } from './components/History'
import { InvestigationView } from './components/InvestigationView'
import { LabPanel } from './components/LabPanel'

export default function App() {
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [alert, setAlert] = useState('')
  const [historyVersion, setHistoryVersion] = useState(0)
  // Stable, because InvestigationView calls it from an effect.
  const refreshHistory = useCallback(() => setHistoryVersion((v) => v + 1), [])
  // When a run you started here finishes, the Lab reminds you to reset the injected fault.
  // Opening an old run from history doesn't count.
  const [startedId, setStartedId] = useState<string | null>(null)
  const [runFinished, setRunFinished] = useState(false)
  const finished = useCallback(() => {
    setRunFinished(true)
    refreshHistory()
  }, [refreshHistory])

  function started(id: string) {
    setSelectedId(id)
    setStartedId(id)
    setRunFinished(false)
    refreshHistory()
  }

  return (
    <div className="flex min-h-screen flex-col lg:h-screen">
      <header className="flex flex-wrap items-baseline gap-x-4 gap-y-1 border-b border-line bg-surface px-6 py-3">
        <h1 className="font-display text-lg font-semibold text-ink">Incident RCA investigator</h1>
        <p className="text-sm text-muted">
          Agents read the sandbox's logs, metrics and deploys, check each other's evidence and name the root cause.
        </p>
      </header>
      <div className="grid min-h-0 flex-1 lg:grid-cols-[20rem_minmax(0,1fr)]">
        <aside className="space-y-8 overflow-y-auto border-line bg-surface p-5 lg:border-r">
          <LabPanel onScenarioChosen={setAlert} remindReset={runFinished && selectedId === startedId} />
          <AlertForm alert={alert} onAlertChange={setAlert} onStarted={started} />
          <History version={historyVersion} selectedId={selectedId} onSelect={setSelectedId} />
        </aside>
        <main className="flex min-h-0 flex-col">
          {selectedId ? (
            <InvestigationView key={selectedId} id={selectedId} onFinished={finished} />
          ) : (
            <div className="m-auto max-w-sm p-6 text-center text-sm text-muted">
              Inject a fault and wait for its symptoms, or paste an alert, then press Investigate. The agents'
              work shows up here live.
            </div>
          )}
        </main>
      </div>
    </div>
  )
}
