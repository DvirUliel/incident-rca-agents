import { Suspense, lazy } from 'react'

// The demo build (`--mode demo`, D50) replays recorded runs from static files. Each build
// loads only its own app, so the demo never ships code that calls the API.
const App = lazy(() => (import.meta.env.MODE === 'demo' ? import('./demo/DemoApp') : import('./App')))

export function Root() {
  return (
    <Suspense>
      <App />
    </Suspense>
  )
}
