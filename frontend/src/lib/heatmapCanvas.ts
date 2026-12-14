import type { Heatmap, Metric } from '../types'
import { colorFor } from './colors'

export interface PixelBuffer {
  data: Uint8ClampedArray
  width: number
  height: number
}

/**
 * Paint one forecast hour into an RGBA buffer, one pixel per grid cell.
 * Cells outside the trip corridor stay transparent. The map stretches this
 * tiny image over the corridor with linear filtering, which is what makes the
 * heatmap look smooth while staying cheap to redraw on every slider move.
 */
export function paintHour(buf: PixelBuffer, heat: Heatmap, metric: Metric, hour: number): void {
  buf.data.fill(0)
  const values = heat[metric]
  const h = Math.max(0, Math.min(heat.hours - 1, Math.round(hour)))
  for (let k = 0; k < heat.cells.length; k++) {
    const [r, g, b, a] = colorFor(metric, values[k * heat.hours + h])
    const p = heat.cells[k] * 4
    buf.data[p] = r
    buf.data[p + 1] = g
    buf.data[p + 2] = b
    buf.data[p + 3] = Math.round(a * 255)
  }
}
