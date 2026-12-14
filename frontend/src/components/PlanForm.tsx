import { useState, type FormEvent } from 'react'
import { localInputToIso, toLocalInput } from '../lib/format'
import type { Place, PlanInput } from '../types'
import { PlaceInput } from './PlaceInput'

const PRESETS: { name: string; origin: Place; destination: Place }[] = [
  {
    name: 'Dallas → Denver',
    origin: { label: 'Dallas, Texas, US', lat: 32.7763, lon: -96.7969 },
    destination: { label: 'Denver, Colorado, US', lat: 39.7392, lon: -104.9849 },
  },
  {
    name: 'Salt Lake City → Cheyenne (I-80)',
    origin: { label: 'Salt Lake City, Utah, US', lat: 40.7596, lon: -111.8868 },
    destination: { label: 'Cheyenne, Wyoming, US', lat: 41.14, lon: -104.8202 },
  },
  {
    name: 'Chicago → Minneapolis',
    origin: { label: 'Chicago, Illinois, US', lat: 41.8756, lon: -87.6244 },
    destination: { label: 'Minneapolis, Minnesota, US', lat: 44.9773, lon: -93.2655 },
  },
]

function nextQuarterHour(): Date {
  const d = new Date()
  d.setSeconds(0, 0)
  d.setMinutes(Math.ceil((d.getMinutes() + 1) / 15) * 15)
  return d
}

interface Props {
  busy: boolean
  onSubmit: (input: PlanInput) => void
}

export function PlanForm({ busy, onSubmit }: Props) {
  const [origin, setOrigin] = useState<Place | null>(PRESETS[0].origin)
  const [destination, setDestination] = useState<Place | null>(PRESETS[0].destination)
  const [departure, setDeparture] = useState(() => toLocalInput(nextQuarterHour()))
  const [load, setLoad] = useState('38000')
  const [spacing, setSpacing] = useState<10 | 25 | 50>(25)
  const [hos, setHos] = useState(true)
  const [error, setError] = useState('')

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const loadLb = Number(load.replace(/,/g, ''))
    if (!origin || !destination) return setError('Pick the origin and destination from the suggestions.')
    if (!departure) return setError('Choose a departure time.')
    if (!Number.isFinite(loadLb) || loadLb < 0 || loadLb > 80000)
      return setError('Load weight must be between 0 and 80,000 lb.')
    setError('')
    onSubmit({
      origin,
      destination,
      departure: localInputToIso(departure),
      load_lb: loadLb,
      interval_mi: spacing,
      hos,
    })
  }

  return (
    <form className="plan-form" onSubmit={submit}>
      <div className="presets" aria-label="Example trips">
        {PRESETS.map((p) => (
          <button
            type="button"
            key={p.name}
            className="chip"
            onClick={() => {
              setOrigin(p.origin)
              setDestination(p.destination)
            }}
          >
            {p.name}
          </button>
        ))}
      </div>
      <PlaceInput label="Origin" value={origin} onChange={setOrigin} placeholder="City, address or lat,lon" />
      <button
        type="button"
        className="swap"
        title="Swap origin and destination"
        aria-label="Swap origin and destination"
        onClick={() => {
          setOrigin(destination)
          setDestination(origin)
        }}
      >
        ⇅
      </button>
      <PlaceInput label="Destination" value={destination} onChange={setDestination} placeholder="City, address or lat,lon" />
      <div className="row">
        <div className="field">
          <label htmlFor="departure">Departure</label>
          <input id="departure" type="datetime-local" value={departure} onChange={(e) => setDeparture(e.target.value)} />
        </div>
        <div className="field narrow">
          <label htmlFor="load">Load (lb)</label>
          <input
            id="load"
            inputMode="numeric"
            value={load}
            onChange={(e) => setLoad(e.target.value)}
            aria-describedby="load-hint"
          />
        </div>
      </div>
      <div id="load-hint" className="hint">
        Over 30,000 lb: 45–54 mph wind is No Travel. Over 40,000 lb: 35–44 mph is Severe.
      </div>
      <div className="row">
        <fieldset className="field">
          <legend>Weather every</legend>
          <div className="segmented">
            {([10, 25, 50] as const).map((v) => (
              <button type="button" key={v} className={spacing === v ? "on" : ""} aria-pressed={spacing === v} onClick={() => setSpacing(v)}>
                {v} mi
              </button>
            ))}
          </div>
        </fieldset>
        <label className="check">
          <input type="checkbox" checked={hos} onChange={(e) => setHos(e.target.checked)} />
          <span>
            HOS rest stops
            <small>30 min after 8 h, 10 h after 11 h</small>
          </span>
        </label>
      </div>
      {error && <div className="error-text">{error}</div>}
      <button className="primary" type="submit" disabled={busy}>
        {busy ? 'Planning routes…' : 'Find the safest route'}
      </button>
    </form>
  )
}
