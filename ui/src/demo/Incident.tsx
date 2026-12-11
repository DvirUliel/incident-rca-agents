import { Compare } from './Compare'
import { incidentRuns, realCause, scenarioOf } from './labels'
import { href } from './route'
import type { DemoIndex } from './types'

type Props = { index: DemoIndex; study: string; scenario: string; attempt: number }

/** One incident: every setup's investigation of it, side by side. */
export function Incident({ index, study, scenario: name, attempt }: Props) {
  const runs = incidentRuns(index, study, name, attempt)
  const scenario = scenarioOf(index, name)
  const studyTitle = index.studies.find((s) => s.id === study)?.title
  const attempts = [...new Set(index.runs.filter((r) => r.study === study && r.scenario === name).map((r) => r.attempt))]
  if (runs.length === 0) return <NotFound />

  return (
    <div className="flex flex-1 flex-col lg:min-h-0">
      <div className="space-y-1.5 border-b border-line px-6 py-4">
        <a href={href({ page: 'incidents' })} className="text-sm text-gold hover:underline">
          All incidents
        </a>
        <h2 className="font-display text-2xl text-ink">{scenario?.alert ?? name}</h2>
        <p className="text-sm text-muted">
          {studyTitle}, run {attempt} of {attempts.length}.
          {attempts.length > 1 && ' Other runs of this incident: '}
          {attempts
            .filter((a) => a !== attempt)
            .map((a, i) => (
              <span key={a}>
                {i > 0 && ', '}
                <a className="text-gold hover:underline" href={href({ page: 'incident', study, scenario: name, attempt: a })}>
                  run {a}
                </a>
              </span>
            ))}
        </p>
        {scenario && (
          <p className="max-w-5xl text-sm leading-relaxed">
            <span className="text-muted">What was injected: </span>
            <span className="text-ink">{realCause(scenario)}.</span>{' '}
            <span className="text-ink/80">{scenario.ground_truth.mechanism}</span>
          </p>
        )}
      </div>
      <Compare key={runs.map((r) => r.id).join()} runs={runs} autoplay speed={2} />
    </div>
  )
}

export function NotFound() {
  return (
    <div className="m-auto space-y-2 p-10 text-center">
      <p className="text-ink">There's no recording at this address.</p>
      <a href={href({ page: 'home' })} className="text-sm text-gold hover:underline">
        Go to the overview
      </a>
    </div>
  )
}
