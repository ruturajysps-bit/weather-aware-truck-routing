import type { Route } from '../types'

export interface TruckPosition {
  lon: number
  lat: number
  state: 'driving' | 'stopped' | 'arrived'
  mile: number
}

/**
 * Where the truck is `t` seconds after departure. The API sends a time for
 * every vertex of the route line (each stop appears twice: arrival and
 * departure), so this is a binary search plus a linear blend.
 */
export function truckAt(route: Route, t: number): TruckPosition {
  const g = route.geometry
  const ts = route.geometry_t
  const last = g.length - 1
  if (t >= ts[last]) return { lon: g[last][0], lat: g[last][1], state: 'arrived', mile: route.distance_mi }
  if (t <= ts[0]) return { lon: g[0][0], lat: g[0][1], state: 'driving', mile: 0 }
  let lo = 0
  let hi = last
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1
    if (ts[mid] <= t) lo = mid
    else hi = mid
  }
  const [x0, y0] = g[lo]
  const [x1, y1] = g[hi]
  const stopped = x0 === x1 && y0 === y1
  const f = ts[hi] > ts[lo] ? (t - ts[lo]) / (ts[hi] - ts[lo]) : 0
  return {
    lon: x0 + (x1 - x0) * f,
    lat: y0 + (y1 - y0) * f,
    state: stopped ? 'stopped' : 'driving',
    mile: mileAt(route, t),
  }
}

/** Approximate mile marker at time t, from the checkpoints' ETAs. */
function mileAt(route: Route, t: number): number {
  const dep = Date.parse(route.checkpoints[0].eta)
  const cps = route.checkpoints
  for (let i = 1; i < cps.length; i++) {
    const t1 = (Date.parse(cps[i].eta) - dep) / 1000
    if (t <= t1) {
      const t0 = (Date.parse(cps[i - 1].eta) - dep) / 1000
      const f = t1 > t0 ? (t - t0) / (t1 - t0) : 0
      return cps[i - 1].mile + (cps[i].mile - cps[i - 1].mile) * f
    }
  }
  return route.distance_mi
}
