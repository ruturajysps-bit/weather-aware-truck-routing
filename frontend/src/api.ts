import { PHOTON_PARAMS, PHOTON_URL, parseCoords, photonPlaces } from './lib/places'
import type { Heatmap, Place, Plan, PlanInput } from './types'

export class ApiError extends Error {}

/**
 * When Open-Meteo rate-limits the server (free hosts share one outgoing IP),
 * the API answers 503 with the exact forecast requests to make. The browser
 * makes them from its own IP, posts the results back, and the server carries
 * on: it still does all the parsing and risk scoring. See open_meteo.py.
 */
interface WeatherRelay {
  token: string
  url: string
  batches: Record<string, string>[]
}

const MAX_RELAYS = 2

async function request<T>(url: string, init?: RequestInit, relays = 0): Promise<T> {
  let resp: Response
  try {
    resp = await fetch(url, init)
  } catch (err) {
    if (init?.signal?.aborted) throw err
    throw new ApiError('Could not reach the server. Check your connection and try again.')
  }
  const data = await resp.json().catch(() => null)
  if (resp.status === 503 && data?.weather_relay && relays < MAX_RELAYS) {
    await relayWeather(data.weather_relay as WeatherRelay, init?.signal ?? undefined)
    return request<T>(url, init, relays + 1)
  }
  if (!resp.ok) {
    throw new ApiError(data?.error ?? `Request failed (HTTP ${resp.status}).`)
  }
  return data as T
}

async function relayWeather(relay: WeatherRelay, signal?: AbortSignal): Promise<void> {
  const pages = await Promise.all(
    relay.batches.map(async (params) => {
      let resp: Response
      try {
        resp = await fetch(`${relay.url}?${new URLSearchParams(params)}`, { signal })
      } catch (err) {
        if (signal?.aborted) throw err
        throw new ApiError('Could not reach the weather service from your browser.')
      }
      if (!resp.ok) {
        throw new ApiError(
          resp.status === 429
            ? 'The weather service is busy. Please try again in a minute.'
            : `The weather service failed (HTTP ${resp.status}).`,
        )
      }
      const data = await resp.json()
      return (Array.isArray(data) ? data : [data]) as { hourly: unknown }[]
    }),
  )
  const results = pages.flat().map((item) => ({ hourly: item.hourly }))
  await request<{ stored: number }>(
    '/api/weather-relay',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: relay.token, results }),
      signal,
    },
    MAX_RELAYS,
  )
}

/**
 * Place search goes from the browser straight to Photon, which allows
 * search-as-you-type and blocks some cloud hosts' IPs. If that fails, the
 * server's /api/geocode (the same Photon search, cached) is tried instead.
 */
export async function searchPlaces(q: string, signal?: AbortSignal): Promise<Place[]> {
  const point = parseCoords(q)
  if (point) return [point]
  try {
    const resp = await fetch(`${PHOTON_URL}?${new URLSearchParams({ q, ...PHOTON_PARAMS })}`, { signal })
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    return photonPlaces((await resp.json()).features ?? [])
  } catch (err) {
    if (signal?.aborted) throw err
    return request<{ results: Place[] }>(`/api/geocode?q=${encodeURIComponent(q)}`, { signal }).then(
      (d) => d.results,
    )
  }
}

export function createPlan(input: PlanInput): Promise<Plan> {
  return request<Plan>('/api/plans', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function getHeatmap(planId: string, signal?: AbortSignal): Promise<Heatmap> {
  return request<Heatmap>(`/api/plans/${planId}/heatmap`, { signal })
}
