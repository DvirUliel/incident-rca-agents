import { useEffect, useState } from 'react'
import { lab } from '../api/client'
import type { LabScenario, LabStatus } from '../api/types'
import { useNow } from '../hooks/useNow'

type Props = { onScenarioChosen: (alert: string) => void; remindReset: boolean }

const LAB_COMMAND = 'uv run uvicorn evals.lab:create_lab --factory --port 8090'

/** Break the sandbox on purpose: pick a scenario, inject it, reset when done. */
export function LabPanel({ onScenarioChosen, remindReset }: Props) {
  const [scenarios, setScenarios] = useState<LabScenario[] | null>(null)
  const [status, setStatus] = useState<LabStatus | null>(null)
  const [selected, setSelected] = useState('')
  const [busy, setBusy] = useState<'inject' | 'reset' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [offline, setOffline] = useState(false)

  useEffect(() => {
    let current = true
    const scenariosLoaded = lab.scenarios()
    scenariosLoaded.then((loaded) => current && setScenarios(loaded)).catch(() => current && setOffline(true))
    lab
      .status()
      .then(async (loaded) => {
        if (!current) return
        setStatus(loaded)
        if (!loaded.injected) return
        setSelected(loaded.injected)
        // After a page reload the fault is still injected, so fill in its alert again:
        // otherwise the alert box is empty and Investigate stays disabled.
        const injected = (await scenariosLoaded).find((s) => s.name === loaded.injected)
        if (current && injected) onScenarioChosen(injected.alert)
      })
      .catch((e: Error) => current && setError(e.message))
    return () => {
      current = false
    }
  }, [onScenarioChosen])

  const injected = scenarios?.find((s) => s.name === status?.injected)
  const readyAt =
    injected && status?.injected_at
      ? new Date(status.injected_at).getTime() + injected.warmup_seconds * 1000
      : null
  const now = useNow(readyAt !== null)
  const warmingUp = readyAt !== null && readyAt > now
  const remind = remindReset && Boolean(status?.injected) && !warmingUp

  function choose(name: string) {
    setSelected(name)
    const scenario = scenarios?.find((s) => s.name === name)
    if (scenario) onScenarioChosen(scenario.alert)
  }

  async function run(action: 'inject' | 'reset') {
    setBusy(action)
    setError(null)
    try {
      setStatus(action === 'inject' ? await lab.inject(selected) : await lab.reset())
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(null)
    }
  }

  if (offline) {
    return (
      <section aria-label="Lab" className="space-y-2 text-sm">
        <h2 className="section-title">Lab</h2>
        <p className="text-muted">
          The lab API isn't running. Start it with <code className="code">{LAB_COMMAND}</code>, or
          paste an alert below.
        </p>
      </section>
    )
  }

  const chosen = scenarios?.find((s) => s.name === selected)
  return (
    <section aria-label="Lab" className="space-y-3 text-sm">
      <h2 className="section-title">Lab</h2>
      <label className="block space-y-1">
        <span className="text-muted">Scenario</span>
        <select
          className="input"
          value={selected}
          onChange={(e) => choose(e.target.value)}
          disabled={!scenarios}
        >
          <option value="" disabled>
            {scenarios ? 'Choose a fault to inject…' : 'Loading…'}
          </option>
          {scenarios?.map((s) => (
            <option key={s.name} value={s.name}>
              {s.name}
            </option>
          ))}
        </select>
      </label>
      {chosen && <p className="text-xs text-muted">{chosen.fault}</p>}
      <div className="flex gap-2">
        <button
          className="button-primary"
          onClick={() => run('inject')}
          disabled={!selected || busy !== null || Boolean(status?.injected)}
        >
          {busy === 'inject' ? 'Injecting…' : 'Inject'}
        </button>
        <button
          className={`button ${remind ? 'border-signal text-signal' : ''}`}
          onClick={() => run('reset')}
          disabled={busy !== null}
        >
          {busy === 'reset' ? 'Resetting…' : 'Reset'}
        </button>
      </div>
      {status && !status.injected && (
        <p role="status" className="text-xs text-ok">
          ● sandbox healthy
        </p>
      )}
      {status?.injected && (
        <div className="space-y-2 rounded-md border border-signal/40 bg-signal/10 p-3">
          <p role="status" className="text-xs text-signal">
            ● {status.injected} injected
          </p>
          {warmingUp && injected && readyAt !== null ? (
            <Countdown
              // Clamped, so a clock that's briefly behind can't show more than the warm-up.
              secondsLeft={Math.min(injected.warmup_seconds, Math.ceil((readyAt - now) / 1000))}
              total={injected.warmup_seconds}
            />
          ) : remind ? (
            <p className="text-sm font-medium text-ink">Done investigating? Reset the sandbox.</p>
          ) : (
            <p className="text-sm font-medium text-ink">Symptoms should be visible. Investigate now.</p>
          )}
        </div>
      )}
      {error && <p className="text-xs text-bad">{error}</p>}
    </section>
  )
}

// Not a live region: a screen reader announcing every second would be noise.
function Countdown({ secondsLeft, total }: { secondsLeft: number; total: number }) {
  const elapsed = Math.min(1, Math.max(0, (total - secondsLeft) / total))
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline gap-2">
        <span className="font-display text-3xl tabular-nums text-ink">{secondsLeft}s</span>
        <span className="text-xs text-muted">until symptoms show in metrics</span>
      </div>
      <div className="h-1 overflow-hidden rounded-full bg-line">
        <div
          className="h-full rounded-full bg-signal transition-[width] duration-1000 ease-linear motion-reduce:transition-none"
          style={{ width: `${elapsed * 100}%` }}
        />
      </div>
    </div>
  )
}
