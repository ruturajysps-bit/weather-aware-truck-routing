import type { Heatmap, Place, Plan, PlanInput } from './types'

export class ApiError extends Error {}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let resp: Response
  try {
    resp = await fetch(url, init)
  } catch {
    throw new ApiError('Could not reach the server. Check your connection and try again.')
  }
  const data = await resp.json().catch(() => null)
  if (!resp.ok) {
    throw new ApiError(data?.error ?? `Request failed (HTTP ${resp.status}).`)
  }
  return data as T
}

export function searchPlaces(q: string, signal?: AbortSignal): Promise<Place[]> {
  return request<{ results: Place[] }>(`/api/geocode?q=${encodeURIComponent(q)}`, { signal }).then(
    (d) => d.results,
  )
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
