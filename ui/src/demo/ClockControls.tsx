import { CLOCK_SPEEDS, type Clock } from '../hooks/useClock'
import { elapsed } from '../lib/format'

/** Play, pause, scrub and speed for a recorded run. */
export function ClockControls({ clock }: { clock: Clock }) {
  return (
    <div className="flex items-center gap-3">
      <button className="button w-20" onClick={clock.playing ? clock.pause : clock.play}>
        {clock.playing ? 'Pause' : clock.t >= clock.end ? 'Replay' : 'Play'}
      </button>
      <input
        type="range"
        aria-label="Position in the recording"
        min={0}
        max={clock.end}
        step={0.1}
        value={clock.t}
        onChange={(e) => clock.seek(Number(e.target.value))}
        className="w-40 accent-gold"
      />
      <span className="w-24 font-mono text-xs tabular-nums text-muted">
        {elapsed(clock.t * 1000)} / {elapsed(clock.end * 1000)}
      </span>
      <div role="group" aria-label="Replay speed" className="flex rounded-md border border-line">
        {CLOCK_SPEEDS.map((speed) => (
          <button
            key={speed}
            aria-pressed={clock.speed === speed}
            onClick={() => clock.setSpeed(speed)}
            className="px-2 py-1 text-xs text-muted tabular-nums aria-pressed:bg-gold/15 aria-pressed:text-gold"
          >
            {speed}×
          </button>
        ))}
      </div>
    </div>
  )
}
