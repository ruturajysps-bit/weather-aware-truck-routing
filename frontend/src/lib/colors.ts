import type { Metric } from '../types'

export type RGBA = [number, number, number, number] // alpha 0-1

export const LEVELS = [
  { level: 0, key: 'low', label: 'Low', color: '#2e9e5b' },
  { level: 1, key: 'moderate', label: 'Moderate', color: '#e3b505' },
  { level: 2, key: 'high', label: 'High', color: '#f07b16' },
  { level: 3, key: 'severe', label: 'Severe', color: '#d62728' },
  { level: 4, key: 'no_travel', label: 'No Travel', color: '#6a1b9a' },
] as const

export function levelColor(level: number): string {
  return LEVELS[Math.max(0, Math.min(4, level))].color
}

function hex(color: string, alpha: number): RGBA {
  const n = parseInt(color.slice(1), 16)
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255, alpha]
}

const [LOW, MOD, HIGH, SEV, NT] = LEVELS.map((l) => l.color)

export interface Scale {
  label: string
  unit: string
  /** Value -> colour stops. Stops sit on the brief's risk thresholds. */
  stops: { value: number; color: RGBA; tick?: string }[]
}

// Each weather scale uses the risk colours at the brief's thresholds, so the
// heatmap legend doubles as the rule table.
export const SCALES: Record<Metric, Scale> = {
  risk: {
    label: 'Risk for this load',
    unit: '',
    stops: [
      { value: 0, color: hex(LOW, 0.16), tick: 'Low' },
      { value: 1, color: hex(MOD, 0.5), tick: 'Mod' },
      { value: 2, color: hex(HIGH, 0.6), tick: 'High' },
      { value: 3, color: hex(SEV, 0.7), tick: 'Severe' },
      { value: 4, color: hex(NT, 0.8), tick: 'No Travel' },
    ],
  },
  wind_mph: {
    label: 'Wind',
    unit: 'mph',
    stops: [
      { value: 0, color: hex(LOW, 0) },
      { value: 10, color: hex(LOW, 0.16), tick: '10' },
      { value: 25, color: hex(MOD, 0.5), tick: '25' },
      { value: 35, color: hex(HIGH, 0.6), tick: '35' },
      { value: 45, color: hex(SEV, 0.7), tick: '45' },
      { value: 55, color: hex(NT, 0.8), tick: '55' },
    ],
  },
  rain_in_hr: {
    label: 'Rain',
    unit: 'in/hr',
    stops: [
      { value: 0, color: hex(LOW, 0) },
      { value: 0.02, color: hex(LOW, 0.2), tick: '0.02' },
      { value: 0.1, color: hex(MOD, 0.5), tick: '0.10' },
      { value: 0.25, color: hex(HIGH, 0.6), tick: '0.25' },
      { value: 0.5, color: hex(SEV, 0.7), tick: '0.50' },
      { value: 1.0, color: hex(NT, 0.8), tick: '1.00' },
    ],
  },
  snow_in_hr: {
    label: 'Snow',
    unit: 'in/hr',
    stops: [
      { value: 0, color: hex(LOW, 0) },
      { value: 0.1, color: hex(LOW, 0.2), tick: '0.1' },
      { value: 0.5, color: hex(MOD, 0.5), tick: '0.5' },
      { value: 1.0, color: hex(HIGH, 0.6), tick: '1' },
      { value: 2.0, color: hex(SEV, 0.7), tick: '2' },
      { value: 3.0, color: hex(NT, 0.8), tick: '3' },
    ],
  },
}

/** Colour for a value: discrete for risk levels, interpolated for weather. */
export function colorFor(metric: Metric, value: number): RGBA {
  const stops = SCALES[metric].stops
  if (metric === 'risk') return stops[Math.max(0, Math.min(4, Math.round(value)))].color
  if (value <= stops[0].value) return stops[0].color
  for (let i = 1; i < stops.length; i++) {
    const a = stops[i - 1]
    const b = stops[i]
    if (value <= b.value) {
      const t = (value - a.value) / (b.value - a.value)
      return a.color.map((c, k) => c + (b.color[k] - c) * t) as RGBA
    }
  }
  return stops[stops.length - 1].color
}

export function cssColor([r, g, b, a]: RGBA): string {
  return `rgba(${Math.round(r)}, ${Math.round(g)}, ${Math.round(b)}, ${a})`
}
