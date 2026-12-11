import type { ReactNode } from 'react'
import type { ToolUser } from '../api/types'
import { useReducedMotion } from '../hooks/useReducedMotion'
import { AGENT_NAMES, type AgentId, type AgentState, type Edge, type Flow, type Shape } from '../lib/flow'
import { percent } from '../lib/format'
import { verifiedCount, type LaneItem, type Timeline } from '../lib/timeline'

// Diagram coordinates. The SVG and the agent boxes share them, so arrows meet the boxes at
// any width: boxes are placed in percent of this 1000 × 400 frame.
const W = 1000
const H = 400
type Point = { x: number; y: number }
type Layout = Partial<Record<AgentId, Point>>

const TEAM: Layout = {
  planner: { x: 500, y: 60 },
  logs: { x: 170, y: 200 },
  metrics: { x: 500, y: 200 },
  deploy: { x: 830, y: 200 },
}
// Only the agents of the graph that ran are drawn (D44).
const LAYOUTS: Record<Shape, Layout> = {
  full: { ...TEAM, judge: { x: 500, y: 340 }, reporter: { x: 830, y: 340 } },
  no_judge: { ...TEAM, reporter: { x: 500, y: 340 } },
  single_agent: { generalist: { x: 330, y: 200 }, reporter: { x: 670, y: 200 } },
}

function at(layout: Layout, agent: AgentId): Point {
  const point = layout[agent]
  if (!point) throw new Error(`${agent} isn't part of this diagram`)
  return point
}

type Props = {
  flow: Flow
  timeline: Timeline
  // Without onSelect the boxes are display only (the side-by-side view).
  selected?: AgentId | null
  onSelect?: (agent: AgentId) => void
  // Small boxes with no text but the name and tool-call dots, to fit two or three side by side.
  compact?: boolean
}

/** The agents as a diagram. Dots run along an arrow while work is moving along it. */
export function FlowGraph({ flow, timeline, selected = null, onSelect, compact = false }: Props) {
  const reducedMotion = useReducedMotion()
  const layout = LAYOUTS[flow.shape]
  return (
    <div className="overflow-x-auto">
      <div className={`relative aspect-[1000/400] w-full ${compact ? 'min-w-[22rem]' : 'min-w-[40rem]'}`}>
        <svg viewBox={`0 0 ${W} ${H}`} className="absolute inset-0 h-full w-full" aria-hidden="true">
          {flow.edges.map((edge) => (
            <EdgePath
              key={`${edge.from}-${edge.to}`}
              edge={edge}
              layout={layout}
              animate={!reducedMotion}
              compact={compact}
            />
          ))}
        </svg>
        {(Object.keys(layout) as AgentId[]).map((agent) => (
          <AgentNode
            key={agent}
            agent={agent}
            point={at(layout, agent)}
            state={flow.agents[agent]}
            selected={agent === selected}
            onSelect={onSelect && (() => onSelect(agent))}
            compact={compact}
          >
            {compact ? (
              <ToolDots lane={agent in timeline.lanes ? timeline.lanes[agent as ToolUser] : []} max={6} />
            ) : (
              <AgentSummary agent={agent} state={flow.agents[agent]} timeline={timeline} />
            )}
          </AgentNode>
        ))}
      </div>
    </div>
  )
}

// The Judge's return arrow runs beside the worker's findings arrow, shifted sideways, so the
// two read as a loop: findings go in on one, follow-up work comes back on the other.
const RETURN_OFFSET = 44

function isReturn(edge: Edge): boolean {
  return edge.from === 'judge' && edge.to !== 'reporter'
}

function pathOf(edge: Edge, layout: Layout): string {
  const a = at(layout, edge.from)
  const b = at(layout, edge.to)
  if (a.y === b.y) return `M ${a.x} ${a.y} L ${b.x} ${b.y}`
  const dx = isReturn(edge) ? RETURN_OFFSET : 0
  const mid = (a.y + b.y) / 2
  return `M ${a.x + dx} ${a.y} C ${a.x + dx} ${mid}, ${b.x + dx} ${mid}, ${b.x + dx} ${b.y}`
}

const STROKE: Record<Edge['state'], string> = {
  idle: 'stroke-line',
  done: 'stroke-gold/45',
  flowing: 'stroke-gold',
  returning: 'stroke-signal',
}

function strokeOf(edge: Edge): string {
  // A return arrow stays amber after use, so the loop it made remains visible.
  return isReturn(edge) && edge.state === 'done' ? 'stroke-signal/45' : STROKE[edge.state]
}

// What's travelling along an arrow, named while it moves.
function labelOf(edge: Edge): string {
  if (edge.state === 'returning') return 'sent back'
  if (edge.from === 'planner') return 'task'
  if (edge.from === 'judge') return 'verdict'
  return edge.from === 'generalist' ? 'finding' : 'findings'
}

function EdgePath({
  edge,
  layout,
  animate,
  compact,
}: {
  edge: Edge
  layout: Layout
  animate: boolean
  compact: boolean
}) {
  // The SVG scales with the box, so a small diagram needs thicker lines and bigger dots.
  const scale = compact ? 2.2 : 1
  const d = pathOf(edge, layout)
  const moving = edge.state === 'flowing' || edge.state === 'returning'
  const a = at(layout, edge.from)
  const b = at(layout, edge.to)
  return (
    <g>
      <path
        d={d}
        fill="none"
        strokeWidth={(moving ? 2 : 1.5) * scale}
        strokeDasharray={edge.state === 'idle' ? '4 6' : undefined}
        className={`transition-colors duration-500 ${strokeOf(edge)}`}
      />
      {moving &&
        animate &&
        [0, 0.45, 0.9].map((delay) => (
          <circle
            key={delay}
            r={4.5 * scale}
            className={edge.state === 'returning' ? 'fill-signal' : 'fill-gold'}
          >
            <animateMotion dur="1.35s" begin={`${delay}s`} repeatCount="indefinite" path={d} />
          </circle>
        ))}
      {moving && !compact && (
        <text
          x={(a.x + b.x) / 2 + (isReturn(edge) ? RETURN_OFFSET + 30 : 0)}
          y={(a.y + b.y) / 2 - 8}
          textAnchor="middle"
          className={`step-in text-[13px] font-medium [paint-order:stroke] stroke-canvas stroke-[5px] ${
            edge.state === 'returning' ? 'fill-signal' : 'fill-gold'
          }`}
        >
          {labelOf(edge)}
        </text>
      )}
    </g>
  )
}

const BORDER: Record<AgentState, string> = {
  idle: 'border-line text-muted',
  active: 'agent-active border-gold text-ink',
  done: 'border-gold/50 text-ink',
  failed: 'border-bad/70 text-ink',
}

function AgentNode({
  agent,
  point: { x, y },
  state,
  selected,
  onSelect,
  compact,
  children,
}: {
  agent: AgentId
  point: Point
  state: AgentState
  selected: boolean
  onSelect: (() => void) | undefined
  compact: boolean
  children: ReactNode
}) {
  // Compact boxes are 30% of the diagram's width, and its columns sit 33% apart, so they never touch.
  const className = `absolute -translate-x-1/2 -translate-y-1/2 rounded-lg border bg-surface text-left transition-colors duration-500 ${
    compact ? 'w-[30%] max-w-[7.5rem] truncate whitespace-nowrap px-2 py-1' : 'w-[11.5rem] px-3 py-2'
  } ${BORDER[state]}`
  const style = { left: `${(x / W) * 100}%`, top: `${(y / H) * 100}%` }
  const content = (
    <>
      <span className="flex items-center justify-between gap-2">
        <span className={`${compact ? 'text-xs' : 'text-sm'} font-semibold`}>
          {AGENT_NAMES[agent]}
          {/* A compact box has no summary line, so screen readers get its state instead. */}
          <span className="sr-only">{compact ? `, ${state}` : ', '}</span>
        </span>
        <StateDot state={state} />
      </span>
      {children}
    </>
  )
  if (!onSelect) {
    return (
      <div style={style} className={className}>
        {content}
      </div>
    )
  }
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      style={style}
      className={`${className} hover:bg-[color-mix(in_srgb,var(--color-surface),white_4%)] ${
        selected ? 'ring-2 ring-gold/60 ring-offset-2 ring-offset-canvas' : ''
      }`}
    >
      {content}
    </button>
  )
}

function StateDot({ state }: { state: AgentState }) {
  const color = { idle: 'bg-line', active: 'bg-gold', done: 'bg-gold/60', failed: 'bg-bad' }[state]
  return <span aria-hidden="true" className={`h-2 w-2 shrink-0 rounded-full ${color}`} />
}

function AgentSummary({ agent, state, timeline }: { agent: AgentId; state: AgentState; timeline: Timeline }) {
  const line = (text: string) => <span className="mt-0.5 block truncate text-xs text-muted">{text}</span>
  if (agent === 'planner') {
    if (state === 'active') return line('Reading the alert…')
    return line(timeline.hypotheses.length ? `${timeline.hypotheses.length} hypotheses, 3 tasks` : 'Waiting')
  }
  if (agent === 'judge') {
    const last = timeline.judgeRounds.at(-1)
    if (state === 'active') return line(`Round ${timeline.judgeRounds.length + 1}: checking evidence…`)
    if (!last) return line('Waiting for findings')
    return line(
      // Short enough for the box: "Round 1: 11/11, accepted".
      `Round ${timeline.judgeRounds.length}: ${verifiedCount(last.checks)}, ${
        last.verdict.decision === 'accept' ? 'accepted' : 'sent back'
      }`,
    )
  }
  if (agent === 'reporter') {
    if (state === 'active') return line('Writing the report…')
    return line(timeline.report ? `Root cause: ${timeline.report.root_cause_service}` : 'Waiting')
  }
  return <WorkerSummary worker={agent} state={state} timeline={timeline} />
}

const MAX_DOTS = 10

function WorkerSummary({ worker, state, timeline }: { worker: ToolUser; state: AgentState; timeline: Timeline }) {
  const lane = timeline.lanes[worker]
  const calls = lane.filter((item) => item.kind === 'tool_call')
  const finding = lane.findLast((item) => item.kind === 'finding')
  const text =
    finding && state !== 'active'
      ? finding.finding.status === 'failed'
        ? 'Failed'
        : `Finding, ${percent(finding.finding.confidence)} sure`
      : state === 'active'
        ? calls.length
          ? `Step ${calls.length}: ${calls.at(-1)?.tool}`
          : worker === 'generalist'
            ? 'Reading the alert…'
            : 'Got its task'
        : 'Waiting for a task'
  return (
    <>
      <span className="mt-0.5 block truncate text-xs text-muted">{text}</span>
      <ToolDots lane={lane} max={MAX_DOTS} />
    </>
  )
}

function ToolDots({ lane, max }: { lane: LaneItem[]; max: number }) {
  const calls = lane.filter((item) => item.kind === 'tool_call')
  if (calls.length === 0) return null
  return (
    <span className="mt-1.5 flex items-center gap-1" aria-label={`${calls.length} tool calls`}>
      {calls.slice(0, max).map((call) => (
        <span key={call.id} className={`step-in h-1.5 w-3 rounded-full ${call.ok ? 'bg-gold/70' : 'bg-bad'}`} />
      ))}
      {calls.length > max && <span className="text-[10px] text-muted">+{calls.length - max}</span>}
    </span>
  )
}
