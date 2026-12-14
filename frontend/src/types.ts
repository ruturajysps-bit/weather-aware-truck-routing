// Shapes returned by the Django API (backend/routing/services).

export type LevelKey = 'low' | 'moderate' | 'high' | 'severe' | 'no_travel'

export interface Place {
  label: string
  lat: number
  lon: number
}

export interface Checkpoint {
  mile: number
  lat: number
  lon: number
  eta: string
  wind_mph: number
  gust_mph: number
  rain_in_hr: number
  snow_in_hr: number
  temp_f: number
  weather_code: number
  level: number
  level_label: string
  wind_level: number
  rain_level: number
  snow_level: number
  wind_raised_by_load: boolean
  reason: string
  miles: number
}

export interface Stop {
  kind: 'break' | 'rest'
  lat: number
  lon: number
  mile: number
  start: string
  end: string
  duration_s: number
}

export interface Route {
  id: string
  label: string
  source: 'osrm' | 'via'
  via: [number, number] | null
  roads: string
  distance_mi: number
  drive_s: number
  trip_s: number
  arrival: string
  geometry: [number, number][] // [lon, lat]
  geometry_t: number[] // seconds after departure at each vertex
  checkpoints: Checkpoint[]
  stops: Stop[]
  risk: {
    miles: Record<LevelKey, number>
    average: number
    max_level: number
    max_label: string
  }
  rank: number
}

export interface Plan {
  plan_id: string
  request: {
    origin: Place
    destination: Place
    departure: string
    load_lb: number
    interval_mi: number
    hos: boolean
  }
  routes: Route[]
  recommended: string
  order: string[]
  explanation: string
  warnings: string[]
  notes: string[]
}

export interface Heatmap {
  plan_id: string
  start: string
  hours: number
  grid: { cols: number; rows: number; corners: [number, number][] }
  cells: number[]
  wind_mph: number[]
  rain_in_hr: number[]
  snow_in_hr: number[]
  risk: number[]
}

export type Metric = 'risk' | 'wind_mph' | 'rain_in_hr' | 'snow_in_hr'

export interface PlanInput {
  origin: Place
  destination: Place
  departure: string // ISO with offset
  load_lb: number
  interval_mi: 10 | 25 | 50
  hos: boolean
}
