import { useMemo } from 'react'
import { FlowGraph } from '../components/FlowGraph'
import { buildFlow } from '../lib/flow'
import { seconds, usd } from '../lib/format'
import { buildTimeline } from '../lib/timeline'
import { demo, firstItems } from './data'
import { SETUPS, SETUP_NAMES, incidentRuns, realCause, scenarioOf } from './labels'
import { href } from './route'
import type { DemoIndex, SetupScore, Study } from './types'
import { useLoad } from './useLoad'

// The incident where the designs differ (D49): the single agent blamed orders in 5 of 6 runs.
const HERO = { study: 'study3', scenario: 'postgres-down', attempt: 1 }

const SPLIT_NAMES = { tuned: 'tuned scenarios', held_out: 'held-out scenarios', hard: 'hard scenarios' } as const

// Spacing that grows with the window's height above 720px, where the page fits at the minimum.
const GAP = 'gap-y-[clamp(1.5rem,calc(1.5rem_+_(100vh_-_720px)_*_0.12),4rem)]'

/** What the system is and what the study found, with one clear way into a replay. */
export function Overview({ index }: { index: DemoIndex }) {
  const team = incidentRuns(index, HERO.study, HERO.scenario, HERO.attempt).find((r) => r.setup === 'full')
  return (
    <div className={`mx-auto grid w-full max-w-7xl flex-1 grid-cols-1 content-center px-6 pt-6 pb-8 ${GAP}`}>
      <section className="grid grid-cols-1 items-center gap-x-12 gap-y-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,34rem)]">
        <div className="space-y-4">
          <h2 className="font-display text-4xl leading-tight text-ink">
            AI agents that find the root cause of a production incident
          </h2>
          <p className="max-w-2xl text-lg leading-relaxed text-ink/85">
            An alert comes in. A Planner splits the work, three specialists search the logs, metrics and deploy
            history in parallel, a Judge re-runs every query they cite, and a Reporter names the root cause.
          </p>
          <p className="max-w-2xl leading-relaxed text-muted">
            Each incident is a fault injected on purpose into a small shop system (gateway, orders, payments), so
            every answer is scored against the real cause. The agents see only what an on-call engineer would.
          </p>
        </div>
        {team && (
          <figure className="rounded-lg border border-line bg-surface px-5 pt-4 pb-3">
            <TeamDiagram id={team.id} />
            <figcaption className="mt-2 text-center text-xs text-muted">
              The team at the end of a recorded run. Each dot is one tool call.
            </figcaption>
          </figure>
        )}
      </section>

      <section aria-labelledby="question" className="space-y-6 border-t border-line pt-[clamp(1.5rem,calc(1.5rem_+_(100vh_-_720px)_*_0.12),4rem)]">
        <h3 id="question" className="font-display text-2xl text-ink">
          The question: does a team of agents beat one strong agent?
        </h3>
        <dl className="grid gap-x-10 gap-y-5 sm:grid-cols-3">
          <Stat value="24 of 25" text="incidents where one agent was about as accurate as the team" />
          <Stat value="6 of 6 vs 1 of 6" text="Postgres down: the team wins when the first clue points the wrong way" />
          <Stat value="2–4× faster" text="one agent, on most incidents" />
        </dl>
        <div className="flex flex-wrap items-center gap-x-8 gap-y-4 pt-2">
          <a
            className="cta group inline-flex items-center gap-3 rounded-lg bg-gold px-7 py-4 text-lg font-semibold text-canvas hover:bg-gold/90"
            href={href({ page: 'incident', ...HERO })}
          >
            Watch the Postgres incident
            <span aria-hidden className="cta-arrow text-2xl leading-none">
              →
            </span>
          </a>
          <a className="text-gold hover:underline" href={href({ page: 'incidents' })}>
            Browse every incident
          </a>
          <a className="text-gold hover:underline" href={href({ page: 'results' })}>
            See all results
          </a>
        </div>
      </section>
    </div>
  )
}

function Stat({ value, text }: { value: string; text: string }) {
  return (
    <div className="border-l-2 border-gold/40 pl-4">
      <dt className="font-display text-3xl text-ink">{value}</dt>
      <dd className="mt-1 leading-relaxed text-muted">{text}</dd>
    </div>
  )
}

// A finished run of the full team, shown still: every agent done, with its tool calls.
function TeamDiagram({ id }: { id: string }) {
  const run = useLoad(id, () => demo.run(id)).data
  const timeline = useMemo(() => buildTimeline(run ? firstItems(run.events, run.events.length) : []), [run])
  const flow = useMemo(() => buildFlow(timeline, 'full'), [timeline])
  return <FlowGraph flow={flow} timeline={timeline} compact />
}

export function Results({ index }: { index: DemoIndex }) {
  const total = index.scores.reduce((n, s) => n + s.runs, 0)
  return (
    <div className="mx-auto grid w-full max-w-7xl grid-cols-1 gap-x-10 gap-y-8 px-6 pt-6 pb-6 xl:grid-cols-[minmax(0,1fr)_21rem]">
      {/* Spacing grows with the window's height above 720px, where the page fits with the
          minimum, so a tall screen gets room instead of empty space at the bottom. */}
      <div className="space-y-[clamp(1.5rem,calc(1.5rem_+_(100vh_-_720px)_*_0.1),3.5rem)]">
        <h2 className="font-display text-3xl leading-tight text-ink">What {total} investigations showed</h2>
        <Findings />
        <ScoreTable studies={index.studies} scores={index.scores} />
      </div>
      <Fairness />
    </div>
  )
}

export function Incidents({ index }: { index: DemoIndex }) {
  return (
    <div className="mx-auto w-full max-w-7xl space-y-6 px-6 pt-6 pb-12">
      <div className="space-y-1">
        <h2 className="font-display text-3xl leading-tight text-ink">Replay an incident</h2>
        <p className="max-w-4xl leading-relaxed text-muted">
          Every setup investigated the same injected incident at the same time. Each mark is one run, in the same order
          as the run buttons: <span className="text-ok">✓</span> named the right cause,{' '}
          <span className="text-bad">✗</span> didn't. Pick a run to watch every setup side by side. Studies 2 and 3
          recorded every step; Study 1 didn't, so it appears in the results only.
        </p>
      </div>
      <IncidentTable index={index} />
    </div>
  )
}

function Findings() {
  const items = [
    ['One agent is often enough.', 'On 24 of 25 incidents one agent was about as accurate as the team, and 2–4× faster.'],
    ['The team wins on a misleading clue.', 'Postgres down: 6 of 6 against 1 of 6, from searching wider.'],
    ['Cost depends on the Judge.', 'Without it the team cost about half of one agent; with it, the same to 30% less.'],
    ['Limits.', 'One small system. The decisive incident was picked after Study 1, then re-tested.'],
  ]
  return (
    <dl className="grid gap-x-10 gap-y-[clamp(1.25rem,calc(1.25rem_+_(100vh_-_720px)_*_0.08),3rem)] md:grid-cols-2">
      {items.map(([title, text]) => (
        <div key={title}>
          <dt className="text-lg font-medium text-ink">{title}</dt>
          <dd className="mt-1.5 leading-relaxed text-muted">{text}</dd>
        </div>
      ))}
    </dl>
  )
}

function Fairness() {
  const items = [
    ['The same incident', 'One injection; every setup investigated it at the same moment, with the same logs and metrics.'],
    ['The same tools and budget', 'The single agent had every tool, the combined 18 tool calls and the strong model.'],
    ['The same check', "Every setup's cited queries were re-run afterwards, as a measurement only."],
    ['Tests written first', 'Scenarios were written and checked before any agent ran; prompts were frozen by a git tag.'],
    ['Exact scoring', 'Right means both the service and the kind of cause match the injected fault.'],
  ]
  return (
    <section aria-labelledby="fairness-title" className="space-y-[clamp(1rem,calc(1rem_+_(100vh_-_720px)_*_0.06),2.5rem)] xl:border-l xl:border-line xl:pl-8">
      <h3 id="fairness-title" className="font-display text-2xl leading-tight text-ink xl:pt-1">
        How the comparison was kept fair
      </h3>
      <dl className="grid gap-x-6 gap-y-[clamp(1rem,calc(1rem_+_(100vh_-_720px)_*_0.1),2.5rem)] md:grid-cols-3 xl:grid-cols-1">
        {items.map(([title, text]) => (
          <div key={title} className="border-l-2 border-gold/40 pl-4">
            <dt className="font-medium text-ink">{title}</dt>
            <dd className="mt-1 text-[0.9375rem] leading-relaxed text-muted">{text}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

function ScoreTable({ studies, scores }: { studies: Study[]; scores: SetupScore[] }) {
  const rows = studies.flatMap((study) => {
    const own = scores.filter((s) => s.study === study.id)
    const splits = [...new Set(own.map((s) => s.split))]
    return splits.map((split) => ({ study, split, scores: own.filter((s) => s.split === split) }))
  })
  return (
    <div className="relative overflow-x-auto rounded-lg border border-line">
      <table className="w-full min-w-[40rem] text-sm">
        <caption className="sr-only">Root cause correct, mean cost and mean time per setup</caption>
        <thead className="bg-surface text-left text-muted">
          <tr>
            <th scope="col" className="px-4 py-2 font-medium">
              Study
            </th>
            {SETUPS.map((setup) => (
              <th key={setup} scope="col" className="px-4 py-2 font-medium">
                {SETUP_NAMES[setup]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.map(({ study, split, scores: row }) => (
            <tr key={`${study.id}-${split}`}>
              <th scope="row" className="px-5 py-[clamp(0.75rem,calc(0.75rem_+_(100vh_-_720px)_*_0.05),1.5rem)] text-left font-normal">
                <span className="block text-ink">{study.title}</span>
                <span className="text-xs text-muted">
                  {SPLIT_NAMES[split]}: {study.question}
                </span>
              </th>
              {SETUPS.map((setup) => (
                <td key={setup} className="px-5 py-[clamp(0.75rem,calc(0.75rem_+_(100vh_-_720px)_*_0.05),1.5rem)] align-top">
                  <ScoreCell score={row.find((s) => s.setup === setup)} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ScoreCell({ score }: { score: SetupScore | undefined }) {
  if (!score) return <span className="text-muted">not run</span>
  return (
    <>
      <span className="block font-display text-lg tabular-nums text-ink">
        {score.correct}/{score.runs}
        <span className="sr-only"> correct</span>
      </span>
      <span className="font-mono text-xs tabular-nums text-muted">
        {usd(score.mean_cost_usd)} · {score.mean_duration_s === null ? '–' : seconds(score.mean_duration_s)}
      </span>
    </>
  )
}

/** Every replayable incident in one table: one row each, every run's answer per setup. */
function IncidentTable({ index }: { index: DemoIndex }) {
  const studies = index.studies.filter((study) => index.runs.some((r) => r.study === study.id))
  return (
    <div className="relative overflow-x-auto rounded-lg border border-line">
      <table className="w-full min-w-[48rem] text-base">
        <caption className="sr-only">Each run's answer, right or wrong, per setup</caption>
        <thead className="bg-surface text-left text-muted">
          <tr>
            <th scope="col" className="px-5 py-3 text-sm font-medium">
              Alert and what was injected
            </th>
            <th scope="col" className="px-5 py-3 text-sm font-medium">
              Watch a run
            </th>
            {SETUPS.map((setup) => (
              <th key={setup} scope="col" className="px-5 py-3 text-sm font-medium">
                {SETUP_NAMES[setup]}
              </th>
            ))}
          </tr>
        </thead>
        {studies.map((study) => {
          const runs = index.runs.filter((r) => r.study === study.id)
          const scenarios = [...new Set(runs.map((r) => r.scenario))]
          return (
            <tbody key={study.id} className="divide-y divide-line border-t border-line">
              <tr>
                <th colSpan={2 + SETUPS.length} scope="colgroup" className="bg-canvas px-5 py-3 text-left text-sm font-medium text-muted">
                  {study.title}
                </th>
              </tr>
              {scenarios.map((name) => (
                <IncidentRow key={name} index={index} study={study.id} name={name} />
              ))}
            </tbody>
          )
        })}
      </table>
    </div>
  )
}

function IncidentRow({ index, study, name }: { index: DemoIndex; study: string; name: string }) {
  const scenario = scenarioOf(index, name)
  const runs = index.runs.filter((r) => r.study === study && r.scenario === name)
  const attempts = [...new Set(runs.map((r) => r.attempt))].sort((a, b) => a - b)
  return (
    <tr>
      <th scope="row" className="px-5 py-5 text-left font-normal">
        <span className="block text-ink">{scenario?.alert ?? name}</span>
        {scenario && <span className="mt-1 block text-sm text-muted">Injected: {realCause(scenario)}</span>}
      </th>
      <td className="px-5 py-5">
        <span className="flex gap-1.5">
          {attempts.map((attempt) => (
            <a
              key={attempt}
              href={href({ page: 'incident', study, scenario: name, attempt })}
              aria-label={`Watch run ${attempt}`}
              className="grid h-9 w-9 place-items-center rounded-md border border-line text-sm text-gold tabular-nums hover:border-gold/60"
            >
              {attempt}
            </a>
          ))}
        </span>
      </td>
      {SETUPS.map((setup) => {
        const own = attempts.map((attempt) => runs.find((r) => r.setup === setup && r.attempt === attempt))
        if (own.every((r) => r === undefined)) {
          return (
            <td key={setup} className="px-5 py-5 text-sm text-muted">
              not run
            </td>
          )
        }
        const right = own.filter((r) => r?.correct).length
        return (
          <td key={setup} className="px-5 py-5">
            {/* One mark per run, in the same order as the run buttons. */}
            <span aria-hidden="true" className="flex gap-2.5 text-lg font-medium">
              {own.map((r, i) => (
                <span key={i} className={r?.correct ? 'text-ok' : 'text-bad'}>
                  {r ? (r.correct ? '✓' : '✗') : '–'}
                </span>
              ))}
            </span>
            <span className="sr-only">
              {right} of {own.length} right
            </span>
          </td>
        )
      })}
    </tr>
  )
}
