import { describe, expect, it } from 'vitest'
import type { Heatmap, Route } from '../types'
import { colorFor } from './colors'
import { duration } from './format'
import { paintHour } from './heatmapCanvas'
import { truckAt } from './track'

const dep = '2026-12-15T12:00:00Z'
const iso = (s: number) => new Date(Date.parse(dep) + s * 1000).toISOString()

// 0 -> 100 lon units east over 2 h, with a 1 h stop half-way (the stop vertex appears twice).
const route = {
  distance_mi: 100,
  geometry: [
    [0, 0],
    [50, 0],
    [50, 0],
    [100, 0],
  ],
  geometry_t: [0, 3600, 7200, 10800],
  checkpoints: [
    { mile: 0, eta: iso(0) },
    { mile: 50, eta: iso(3600) },
    { mile: 100, eta: iso(10800) },
  ],
} as unknown as Route

describe('truckAt', () => {
  it('interpolates while driving', () => {
    const p = truckAt(route, 1800)
    expect(p.lon).toBeCloseTo(25)
    expect(p.state).toBe('driving')
    expect(p.mile).toBeCloseTo(25)
  })
  it('holds position during a stop', () => {
    const p = truckAt(route, 5000)
    expect(p.lon).toBe(50)
    expect(p.state).toBe('stopped')
  })
  it('is at the destination after arrival', () => {
    const p = truckAt(route, 99999)
    expect(p).toMatchObject({ lon: 100, state: 'arrived', mile: 100 })
  })
})

describe('colorFor', () => {
  it('uses the risk colour at each threshold', () => {
    expect(colorFor('wind_mph', 45)).toEqual(colorFor('risk', 3))
    expect(colorFor('rain_in_hr', 0.25)).toEqual(colorFor('risk', 2))
    expect(colorFor('snow_in_hr', 3)).toEqual(colorFor('risk', 4))
  })
  it('interpolates between thresholds and clamps above the top', () => {
    const mid = colorFor('wind_mph', 30)
    const lo = colorFor('wind_mph', 25)
    const hi = colorFor('wind_mph', 35)
    expect(mid[3]).toBeCloseTo((lo[3] + hi[3]) / 2)
    expect(colorFor('wind_mph', 90)).toEqual(colorFor('wind_mph', 55))
  })
  it('calm air is fully transparent', () => {
    expect(colorFor('wind_mph', 0)[3]).toBe(0)
    expect(colorFor('rain_in_hr', 0)[3]).toBe(0)
  })
})

describe('paintHour', () => {
  it('writes one pixel per corridor cell for the chosen hour', () => {
    const heat = {
      hours: 2,
      grid: { cols: 3, rows: 1, corners: [] },
      cells: [0, 2], // cell 1 is outside the corridor
      risk: [0, 3, 4, 4], // cell0: h0 Low, h1 Severe; cell2: No Travel both hours
      wind_mph: [],
      rain_in_hr: [],
      snow_in_hr: [],
    } as unknown as Heatmap
    const buf = { data: new Uint8ClampedArray(3 * 4), width: 3, height: 1 }
    paintHour(buf, heat, 'risk', 1)
    const severe = colorFor('risk', 3)
    expect(Array.from(buf.data.slice(0, 4))).toEqual([severe[0], severe[1], severe[2], Math.round(severe[3] * 255)])
    expect(Array.from(buf.data.slice(4, 8))).toEqual([0, 0, 0, 0])
    expect(buf.data[11]).toBe(Math.round(colorFor('risk', 4)[3] * 255))
  })
})

describe('duration', () => {
  it('formats hours and minutes', () => {
    expect(duration(3600 * 24 + 49 * 60)).toBe('24h 49m')
    expect(duration(45 * 60)).toBe('45 min')
  })
})
