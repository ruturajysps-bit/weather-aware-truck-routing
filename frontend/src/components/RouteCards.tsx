import { memo } from 'react'
import { LEVELS, levelColor } from '../lib/colors'
import { clock, duration, miles } from '../lib/format'
import type { Plan, Route } from '../types'

/** Risk along the route as a bar: each checkpoint's stretch of road in its level's colour. */
export function RiskStrip({ route }: { route: Route }) {
  return (
    <div className="strip" role="img" aria-label={`Risk along ${route.label}: worst level ${route.risk.max_label}`}>
      {route.checkpoints.map((cp, i) => (
        <span
          key={i}
          style={{ flexGrow: cp.miles, background: levelColor(cp.level) }}
          title={`Mile ${cp.mile}: ${cp.level_label}`}
        />
      ))}
    </div>
  )
}

function RouteCard({ route, recommended, selected, onSelect }: {
  route: Route
  recommended: boolean
  selected: boolean
  onSelect: () => void
}) {
  const m = route.risk.miles
  const stops = route.stops.length
  return (
    <button
      type="button"
      className={`route-card${selected ? ' selected' : ''}${recommended ? ' recommended' : ''}`}
      onClick={onSelect}
      aria-pressed={selected}
    >
      <div className="card-head">
        <span className="route-id">{route.id}</span>
        <span className="card-title">
          {route.label}
          {route.source === 'via' && <span className="tag" title="Built by routing through a via point">via point</span>}
        </span>
        {recommended ? <span className="badge best">Recommended</span> : <span className="badge">#{route.rank}</span>}
      </div>
      {route.roads && <div className="roads" title={route.roads}>via {route.roads}</div>}
      <div className="stats">
        <div>
          <b>{miles(route.distance_mi)}</b>
          <small>distance</small>
        </div>
        <div>
          <b>{duration(route.trip_s)}</b>
          <small>{stops ? `incl. ${stops} stop${stops > 1 ? 's' : ''}` : 'trip time'}</small>
        </div>
        <div>
          <b>{clock(route.arrival)}</b>
          <small>arrival</small>
        </div>
      </div>
      <RiskStrip route={route} />
      <div className="risk-row">
        {(['no_travel', 'severe', 'high', 'moderate'] as const).map((key) => {
          const lv = LEVELS.find((l) => l.key === key)!
          if (key === 'no_travel' && !m.no_travel) return null
          return (
            <span key={key} className={m[key] ? '' : 'zero'}>
              <i style={{ background: lv.color }} />
              {lv.label} {miles(m[key])}
            </span>
          )
        })}
        <span title="Mile-weighted average level, Low = 0 … No Travel = 4">avg {route.risk.average.toFixed(2)}</span>
      </div>
    </button>
  )
}

interface Props {
  plan: Plan
  selectedId: string
  onSelect: (id: string) => void
}

export const RouteCards = memo(function RouteCards({ plan, selectedId, onSelect }: Props) {
  const byRank = [...plan.routes].sort((a, b) => a.rank - b.rank)
  return (
    <section className="results" aria-label="Route options">
      {plan.warnings.map((w) => (
        <div key={w} className="warning" role="alert">
          {w}
        </div>
      ))}
      <div className="explanation">
        <strong>Why this route?</strong> {plan.explanation}
        <div className="rule">
          Ranking: fewest No Travel → Severe → High miles, then lowest average risk, then shortest trip time.
        </div>
      </div>
      {byRank.map((r) => (
        <RouteCard
          key={r.id}
          route={r}
          recommended={r.id === plan.recommended}
          selected={r.id === selectedId}
          onSelect={() => onSelect(r.id)}
        />
      ))}
    </section>
  )
})
