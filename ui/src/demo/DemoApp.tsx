import { demo } from './data'
import { DemoRunView } from './DemoRunView'
import { Incident, NotFound } from './Incident'
import { Incidents, Overview, Results } from './Overview'
import { href, useRoute, type Route } from './route'
import { useLoad } from './useLoad'

/** The public demo: recorded runs replayed from static files, with no backend (D50). */
export default function DemoApp() {
  const route = useRoute()
  const index = useLoad('index', demo.index)

  return (
    // On a desktop every page fills exactly one screen: the page never scrolls, and the
    // replays size themselves to the window. On a small window only the content area scrolls.
    <div className="flex min-h-screen flex-col lg:h-screen">
      <header className="sticky top-0 z-10 flex flex-wrap items-center gap-x-8 gap-y-2 border-b border-line bg-surface px-6 py-3">
        <a href={href({ page: 'home' })} className="font-display text-lg font-semibold text-ink">
          Incident RCA investigator
        </a>
        <Nav current={route} />
        <p className="ml-auto text-sm text-muted max-md:hidden">Recorded runs. Nothing here calls a model.</p>
      </header>
      <main className="flex min-h-0 flex-1 flex-col lg:overflow-y-auto">
        {index.error ? (
          <p className="m-auto p-6 text-sm text-bad">{index.error}</p>
        ) : !index.data ? (
          <p className="m-auto p-6 text-sm text-muted">Loading…</p>
        ) : route.page === 'home' ? (
          <Overview index={index.data} />
        ) : route.page === 'incidents' ? (
          <Incidents index={index.data} />
        ) : route.page === 'results' ? (
          <Results index={index.data} />
        ) : route.page === 'incident' ? (
          <Incident index={index.data} {...route} />
        ) : index.data.runs.some((r) => r.id === route.id) ? (
          <DemoRunView key={route.id} index={index.data} id={route.id} />
        ) : (
          <NotFound />
        )}
      </main>
    </div>
  )
}

const SECTIONS = [
  { route: { page: 'home' }, label: 'Overview' },
  { route: { page: 'incidents' }, label: 'Incidents' },
  { route: { page: 'results' }, label: 'Results' },
] as const satisfies readonly { route: Route; label: string }[]

// One incident and one run belong to the Incidents section.
function sectionOf(route: Route): Route['page'] {
  return route.page === 'incident' || route.page === 'run' ? 'incidents' : route.page
}

function Nav({ current }: { current: Route }) {
  const active = sectionOf(current)
  return (
    <nav aria-label="Sections">
      <ul className="flex gap-1">
        {SECTIONS.map(({ route, label }) => (
          <li key={label}>
            <a
              href={href(route)}
              aria-current={route.page === active ? 'page' : undefined}
              className="rounded-md px-3 py-1.5 text-sm text-muted hover:text-ink aria-[current=page]:bg-gold/15 aria-[current=page]:text-gold"
            >
              {label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  )
}
