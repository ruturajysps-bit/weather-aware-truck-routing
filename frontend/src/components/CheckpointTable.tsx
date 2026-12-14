import { memo } from 'react'
import { levelColor } from '../lib/colors'
import { clock, duration } from '../lib/format'
import type { Route } from '../types'

interface Props {
  route: Route
  onFocus: (index: number) => void
}

export const CheckpointTable = memo(function CheckpointTable({ route, onFocus }: Props) {
  return (
    <details className="checkpoints">
      <summary>
        {route.label}: {route.checkpoints.length} weather checkpoints
        {route.stops.length > 0 && `, ${route.stops.length} HOS stops`}
      </summary>
      <table>
        <thead>
          <tr>
            <th>Mile</th>
            <th>ETA</th>
            <th>Wind</th>
            <th>Rain</th>
            <th>Snow</th>
            <th>Risk</th>
          </tr>
        </thead>
        <tbody>
          {route.checkpoints.map((cp, i) => (
            <tr key={i} onClick={() => onFocus(i)} title={cp.reason}>
              <td>{cp.mile.toFixed(0)}</td>
              <td>{clock(cp.eta)}</td>
              <td>
                {cp.wind_mph.toFixed(0)}
                <small> mph</small>
              </td>
              <td>{cp.rain_in_hr.toFixed(2)}</td>
              <td>{cp.snow_in_hr.toFixed(1)}</td>
              <td>
                <span className="pill" style={{ background: levelColor(cp.level) }}>
                  {cp.level_label}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {route.stops.length > 0 && (
        <ul className="stops">
          {route.stops.map((s, i) => (
            <li key={i}>
              {s.kind === 'rest' ? '🛏' : '☕'} Mile {s.mile.toFixed(0)}: {s.kind === 'rest' ? '10-hour rest' : '30-min break'}{' '}
              {clock(s.start)} – {clock(s.end)} ({duration(s.duration_s)})
            </li>
          ))}
        </ul>
      )}
    </details>
  )
})
