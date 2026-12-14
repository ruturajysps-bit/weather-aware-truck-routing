import { useEffect } from 'react'
import { SCALES, cssColor } from '../lib/colors'
import { clock } from '../lib/format'
import type { TruckPosition } from '../lib/track'
import type { Metric } from '../types'

interface Props {
  start: string | null // first forecast hour (ISO)
  hours: number // 49 frames: T+0 ... T+48
  hour: number
  onHour: (h: number) => void
  metric: Metric
  onMetric: (m: Metric) => void
  playing: boolean
  onPlaying: (p: boolean) => void
  tripHours: number // selected route's trip length, to shade on the track
  truck: TruckPosition | null
  routeLabel: string
  loading: boolean
  error: string
}

const METRICS: Metric[] = ['risk', 'wind_mph', 'rain_in_hr', 'snow_in_hr']

export function TimeSlider(p: Props) {
  const max = Math.max(0, p.hours - 1)

  // Play: one forecast hour every 400 ms, looping back to T+0.
  const { playing, hour, onHour } = p
  useEffect(() => {
    if (!playing) return
    const id = window.setTimeout(() => onHour(hour >= max ? 0 : hour + 1), 400)
    return () => window.clearTimeout(id)
  }, [playing, hour, max, onHour])

  const at = p.start ? new Date(Date.parse(p.start) + p.hour * 3600_000) : null
  const tripPct = max ? Math.min(100, (p.tripHours / max) * 100) : 0
  const scale = SCALES[p.metric]

  return (
    <div className="time-panel" aria-label="Weather forecast over time">
      <div className="time-top">
        <button
          type="button"
          className="play"
          onClick={() => p.onPlaying(!p.playing)}
          disabled={!p.start}
          aria-label={p.playing ? 'Pause' : 'Play forecast'}
        >
          {p.playing ? '❚❚' : '▶'}
        </button>
        <div className="time-label">
          <b>{at ? clock(at) : '—'}</b>
          <span>
            T+{p.hour} h{' '}
            {p.truck &&
              `· ${p.routeLabel} truck ${
                p.truck.state === 'arrived' ? 'has arrived' : p.truck.state === 'stopped' ? `resting at mile ${p.truck.mile.toFixed(0)}` : `at mile ${p.truck.mile.toFixed(0)}`
              }`}
          </span>
        </div>
        <div className="segmented small" role="group" aria-label="Heatmap layer">
          {METRICS.map((m) => (
            <button type="button" key={m} className={p.metric === m ? 'on' : ''} aria-pressed={p.metric === m} onClick={() => p.onMetric(m)}>
              {SCALES[m].label.split(' ')[0]}
            </button>
          ))}
        </div>
      </div>
      <div className="slider-wrap">
        <div className="trip-band" style={{ width: `${tripPct}%` }} title="While the selected route's truck is on the road" />
        <input
          type="range"
          min={0}
          max={max}
          step={1}
          value={p.hour}
          disabled={!p.start}
          onChange={(e) => p.onHour(Number(e.target.value))}
          aria-label="Forecast hour after departure"
          aria-valuetext={at ? `${p.hour} hours after departure, ${clock(at)}` : undefined}
        />
        <div className="ticks">
          {[0, 12, 24, 36, 48].map((h) => (
            <span key={h}>+{h}h</span>
          ))}
        </div>
      </div>
      <div className="legend">
        <span className="legend-title">
          {scale.label}
          {scale.unit && ` (${scale.unit})`}
        </span>
        <div className="legend-bar">
          {scale.stops
            .filter((s) => s.tick)
            .map((s) => (
              <span key={s.value}>
                <i style={{ background: cssColor([s.color[0], s.color[1], s.color[2], Math.max(0.35, s.color[3])]) }} />
                {s.tick}
              </span>
            ))}
        </div>
        {p.loading && <span className="muted">Loading forecast grid…</span>}
        {p.error && <span className="error-text">{p.error}</span>}
        {p.truck && p.tripHours > max && <span className="muted">This trip runs past +48 h.</span>}
      </div>
    </div>
  )
}
