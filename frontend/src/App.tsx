import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPlan, getHeatmap } from './api'
import { CheckpointTable } from './components/CheckpointTable'
import { MapView, type Focus } from './components/MapView'
import { PlanForm } from './components/PlanForm'
import { RouteCards } from './components/RouteCards'
import { TimeSlider } from './components/TimeSlider'
import { dateTime, timeZoneName } from './lib/format'
import { truckAt } from './lib/track'
import type { Heatmap, Metric, Plan, PlanInput } from './types'

const HOUR_MS = 3600_000
const SLIDER_PANEL_PX = 150

function floorHour(iso: string): number {
  return Math.floor(Date.parse(iso) / HOUR_MS) * HOUR_MS
}

export default function App() {
  const [plan, setPlan] = useState<Plan | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [selectedId, setSelectedId] = useState('')
  const [heat, setHeat] = useState<Heatmap | null>(null)
  const [heatLoading, setHeatLoading] = useState(false)
  const [heatError, setHeatError] = useState('')
  const [hour, setHour] = useState(0)
  const [metric, setMetric] = useState<Metric>('risk')
  const [playing, setPlaying] = useState(false)
  const [focus, setFocus] = useState<Focus | null>(null)
  const heatRequest = useRef<AbortController | null>(null)

  const submit = useCallback(async (input: PlanInput) => {
    heatRequest.current?.abort()
    setBusy(true)
    setError('')
    setPlaying(false)
    try {
      const p = await createPlan(input)
      setPlan(p)
      setSelectedId(p.recommended)
      setHour(0)
      setHeat(null)
      setFocus(null)
      // Routes are on screen now; the corridor heatmap follows.
      const ctrl = new AbortController()
      heatRequest.current = ctrl
      setHeatLoading(true)
      setHeatError('')
      getHeatmap(p.plan_id, ctrl.signal)
        .then(setHeat)
        .catch((e: Error) => e.name !== 'AbortError' && setHeatError(e.message))
        .finally(() => !ctrl.signal.aborted && setHeatLoading(false))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }, [])

  useEffect(() => () => heatRequest.current?.abort(), [])

  const selected = plan?.routes.find((r) => r.id === selectedId) ?? null
  const sliderStart = heat?.start ?? (plan ? new Date(floorHour(plan.request.departure)).toISOString() : null)
  const departureMs = plan ? Date.parse(plan.request.departure) : 0
  const startMs = sliderStart ? Date.parse(sliderStart) : 0

  const truck = useMemo(() => {
    if (!selected || !sliderStart) return null
    const t = Math.max(0, (startMs + hour * HOUR_MS - departureMs) / 1000)
    return truckAt(selected, t)
  }, [selected, sliderStart, startMs, hour, departureMs])

  const focusCheckpoint = useCallback(
    (index: number) => setFocus((f) => ({ routeId: selectedId, index, nonce: (f?.nonce ?? 0) + 1 })),
    [selectedId],
  )

  return (
    <div className="app">
      <aside className="sidebar">
        <header className="brand">
          <h1>Weather-Aware Truck Routing</h1>
          <p>Three routes, weather at every checkpoint when the truck gets there, and the safest pick.</p>
        </header>
        <PlanForm busy={busy} onSubmit={submit} />
        {error && (
          <div className="warning" role="alert">
            {error}
          </div>
        )}
        {plan && (
          <>
            <div className="trip-line">
              {plan.request.origin.label.split(',')[0]} → {plan.request.destination.label.split(',')[0]} · departs{' '}
              {dateTime(plan.request.departure)} · {plan.request.load_lb.toLocaleString()} lb
            </div>
            <RouteCards plan={plan} selectedId={selectedId} onSelect={setSelectedId} />
            {selected && <CheckpointTable route={selected} onFocus={focusCheckpoint} />}
            <ul className="notes">
              {plan.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
              <li>Times are shown in your time zone ({timeZoneName()}).</li>
            </ul>
          </>
        )}
        <footer className="credits">
          Routes © OSRM / OpenStreetMap contributors · Weather: Open-Meteo.com · Places: Photon by Komoot · Map:
          OpenFreeMap
        </footer>
      </aside>
      <main className="map-area">
        <MapView
          plan={plan}
          selectedId={selectedId}
          onSelect={setSelectedId}
          heat={heat}
          hour={hour}
          metric={metric}
          truck={truck}
          focus={focus}
          bottomPadding={plan ? SLIDER_PANEL_PX : 0}
        />
        {busy && <div className="map-busy">Planning routes and fetching forecasts…</div>}
        {plan && (
          <TimeSlider
            start={sliderStart}
            hours={heat?.hours ?? 49}
            hour={hour}
            onHour={setHour}
            metric={metric}
            onMetric={setMetric}
            playing={playing}
            onPlaying={setPlaying}
            tripHours={selected ? (selected.trip_s * 1000 + departureMs - startMs) / HOUR_MS : 0}
            truck={truck}
            routeLabel={selected?.label ?? ''}
            loading={heatLoading}
            error={heatError}
          />
        )}
      </main>
    </div>
  )
}
