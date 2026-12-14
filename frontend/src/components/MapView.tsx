import * as maplibregl from 'maplibre-gl'
import type { GeoJSONSource, ImageSource, Map as MlMap } from 'maplibre-gl'
// MapLibre v6 runs tile parsing in a separate worker file. Bundled, it can't
// find that file on its own, so Vite emits it as an asset and we point to it.
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import type { FeatureCollection } from 'geojson'
import 'maplibre-gl/dist/maplibre-gl.css'
import { useEffect, useRef, useState } from 'react'
import { LEVELS } from '../lib/colors'
import { clock, duration } from '../lib/format'
import { paintHour } from '../lib/heatmapCanvas'
import type { TruckPosition } from '../lib/track'
import type { Checkpoint, Heatmap, Metric, Plan, Route, Stop } from '../types'

// Free vector tiles, no key needed (https://openfreemap.org). Light and quiet,
// so routes, risk colours and the heatmap stand out.
const STYLE_URL = 'https://tiles.openfreemap.org/styles/positron'
const SELECTED = '#1d4ed8'
const UPSCALE = 8 // heatmap image pixels per grid cell after smoothing
const OTHER = '#64748b'

export interface Focus {
  routeId: string
  index: number
  nonce: number
}

interface Props {
  plan: Plan | null
  selectedId: string
  onSelect: (id: string) => void
  heat: Heatmap | null
  hour: number
  metric: Metric
  truck: TruckPosition | null
  focus: Focus | null
  bottomPadding: number
}

maplibregl.setWorkerUrl(workerUrl)

type FC = FeatureCollection
const empty = (): FC => ({ type: 'FeatureCollection', features: [] })

const levelColorExpr = [
  'match',
  ['get', 'level'],
  ...LEVELS.flatMap((l) => [l.level, l.color]),
  '#999',
] as unknown as maplibregl.ExpressionSpecification

function esc(s: string): string {
  return s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)
}

function checkpointHtml(route: Route, cp: Checkpoint): string {
  const lv = LEVELS[cp.level]
  return `
    <div class="pop">
      <div class="pop-head"><b>${esc(route.label)}</b> · mile ${cp.mile.toFixed(0)}</div>
      <div>ETA <b>${esc(clock(cp.eta))}</b></div>
      <div class="pop-grid">
        <span>Wind</span><b>${cp.wind_mph.toFixed(0)} mph</b><small>gust ${cp.gust_mph.toFixed(0)}</small>
        <span>Rain</span><b>${cp.rain_in_hr.toFixed(2)} in/hr</b><small></small>
        <span>Snow</span><b>${cp.snow_in_hr.toFixed(2)} in/hr</b><small>${cp.temp_f.toFixed(0)}°F</small>
      </div>
      <div class="pop-level" style="background:${lv.color}">${esc(cp.level_label)}</div>
      <div class="pop-reason">${esc(cp.reason)}</div>
    </div>`
}

function stopHtml(s: Stop): string {
  const what = s.kind === 'rest' ? '10-hour rest (HOS)' : '30-minute break (HOS)'
  return `<div class="pop"><div class="pop-head"><b>${what}</b></div>
    <div>Mile ${s.mile.toFixed(0)} · ${esc(clock(s.start))} – ${esc(clock(s.end))}</div></div>`
}

function routesFC(plan: Plan, selectedId: string): FC {
  return {
    type: 'FeatureCollection',
    features: plan.routes.map((r) => ({
      type: 'Feature',
      properties: { id: r.id, selected: r.id === selectedId },
      geometry: { type: 'LineString', coordinates: r.geometry },
    })),
  }
}

function checkpointsFC(plan: Plan, selectedId: string): FC {
  return {
    type: 'FeatureCollection',
    features: plan.routes.flatMap((r) =>
      r.checkpoints.map((cp, i) => ({
        type: 'Feature' as const,
        properties: { route: r.id, index: i, level: cp.level, selected: r.id === selectedId },
        geometry: { type: 'Point' as const, coordinates: [cp.lon, cp.lat] },
      })),
    ),
  }
}

function stopsFC(route: Route | undefined): FC {
  if (!route) return empty()
  return {
    type: 'FeatureCollection',
    features: route.stops.map((s, i) => ({
      type: 'Feature',
      properties: { route: route.id, index: i, kind: s.kind },
      geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
    })),
  }
}

function pillElement(route: Route, recommended: boolean, onClick: () => void): HTMLElement {
  const el = document.createElement('button')
  el.type = 'button'
  el.className = `map-pill${recommended ? ' best' : ''}`
  el.innerHTML = `<b>${esc(route.id)}</b>${recommended ? ' ★' : ''} ${esc(duration(route.trip_s))}`
  el.title = `${route.label}: ${route.distance_mi.toFixed(0)} mi, worst risk ${route.risk.max_label}`
  el.addEventListener('click', (e) => {
    e.stopPropagation()
    onClick()
  })
  return el
}

export function MapView({ plan, selectedId, onSelect, heat, hour, metric, truck, focus, bottomPadding }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MlMap | null>(null)
  const [ready, setReady] = useState(false)
  const popup = useRef<maplibregl.Popup | null>(null)
  const markers = useRef<maplibregl.Marker[]>([])
  const truckMarker = useRef<maplibregl.Marker | null>(null)
  const canvases = useRef<{ cells: HTMLCanvasElement; smooth: HTMLCanvasElement; pixels: ImageData } | null>(null)
  // Latest props for map event handlers registered once.
  const live = useRef({ plan, onSelect })
  useEffect(() => {
    live.current = { plan, onSelect }
  }, [plan, onSelect])

  // Create the map once.
  useEffect(() => {
    const map = new maplibregl.Map({
      container: container.current!,
      style: STYLE_URL,
      center: [-98.6, 39.5],
      zoom: 3.4,
      attributionControl: { compact: true },
      dragRotate: false,
      pitchWithRotate: false,
    })
    mapRef.current = map
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right')
    map.addControl(new maplibregl.ScaleControl({ unit: 'imperial' }), 'bottom-right')
    popup.current = new maplibregl.Popup({ closeButton: false, maxWidth: '260px', offset: 10 })

    map.on('load', () => {
      const firstSymbol = map.getStyle().layers.find((l) => l.type === 'symbol')?.id
      map.addSource('heat', {
        type: 'image',
        coordinates: [[-100, 40], [-99, 40], [-99, 39], [-100, 39]],
      } as maplibregl.ImageSourceSpecification)
      map.addLayer(
        {
          id: 'heat',
          type: 'raster',
          source: 'heat',
          paint: { 'raster-opacity': 0.9, 'raster-resampling': 'linear', 'raster-fade-duration': 0 },
        },
        firstSymbol,
      )
      map.addSource('routes', { type: 'geojson', data: empty() })
      map.addLayer(
        {
          id: 'routes-casing',
          type: 'line',
          source: 'routes',
          layout: { 'line-join': 'round', 'line-cap': 'round', 'line-sort-key': ['case', ['get', 'selected'], 1, 0] },
          paint: { 'line-color': '#ffffff', 'line-width': ['case', ['get', 'selected'], 9, 6], 'line-opacity': 0.9 },
        },
        firstSymbol,
      )
      map.addLayer(
        {
          id: 'routes',
          type: 'line',
          source: 'routes',
          layout: { 'line-join': 'round', 'line-cap': 'round', 'line-sort-key': ['case', ['get', 'selected'], 1, 0] },
          paint: {
            'line-color': ['case', ['get', 'selected'], SELECTED, OTHER],
            'line-width': ['case', ['get', 'selected'], 5, 3],
            'line-opacity': ['case', ['get', 'selected'], 1, 0.75],
          },
        },
        firstSymbol,
      )
      map.addSource('checkpoints', { type: 'geojson', data: empty() })
      map.addLayer({
        id: 'checkpoints',
        type: 'circle',
        source: 'checkpoints',
        layout: { 'circle-sort-key': ['case', ['get', 'selected'], 1, 0] },
        paint: {
          'circle-color': levelColorExpr,
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 4, ['case', ['get', 'selected'], 4.5, 2.5], 9, ['case', ['get', 'selected'], 8, 5]],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': ['case', ['get', 'selected'], 1.5, 1],
          'circle-opacity': ['case', ['get', 'selected'], 1, 0.7],
          'circle-stroke-opacity': ['case', ['get', 'selected'], 1, 0.7],
        },
      })
      map.addSource('stops', { type: 'geojson', data: empty() })
      map.addLayer({
        id: 'stops',
        type: 'circle',
        source: 'stops',
        paint: {
          'circle-color': '#ffffff',
          'circle-radius': 6,
          'circle-stroke-color': '#0f172a',
          'circle-stroke-width': ['case', ['==', ['get', 'kind'], 'rest'], 3, 1.5],
        },
      })

      const showCheckpoint = (e: maplibregl.MapLayerMouseEvent) => {
        const f = e.features?.[0]
        const plan = live.current.plan
        if (!f || !plan) return
        const route = plan.routes.find((r) => r.id === f.properties.route)
        const cp = route?.checkpoints[f.properties.index]
        if (!route || !cp) return
        map.getCanvas().style.cursor = 'pointer'
        popup.current!.setLngLat([cp.lon, cp.lat]).setHTML(checkpointHtml(route, cp)).addTo(map)
      }
      map.on('mousemove', 'checkpoints', showCheckpoint)
      map.on('click', 'checkpoints', (e) => {
        showCheckpoint(e)
        const id = e.features?.[0]?.properties.route
        if (id) live.current.onSelect(id)
      })
      map.on('mouseleave', 'checkpoints', () => {
        map.getCanvas().style.cursor = ''
        popup.current!.remove()
      })
      map.on('mousemove', 'stops', (e) => {
        const f = e.features?.[0]
        const route = live.current.plan?.routes.find((r) => r.id === f?.properties.route)
        const stop = route?.stops[f?.properties.index]
        if (!stop) return
        popup.current!.setLngLat([stop.lon, stop.lat]).setHTML(stopHtml(stop)).addTo(map)
      })
      map.on('mouseleave', 'stops', () => popup.current!.remove())
      map.on('click', 'routes', (e) => {
        const id = e.features?.[0]?.properties.id
        if (id) live.current.onSelect(id)
      })
      map.on('mouseenter', 'routes', () => (map.getCanvas().style.cursor = 'pointer'))
      map.on('mouseleave', 'routes', () => (map.getCanvas().style.cursor = ''))
      setReady(true)
    })
    return () => {
      map.remove()
      mapRef.current = null
    }
  }, [])

  // New plan: fit the map to all routes and place the route labels.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    markers.current.forEach((m) => m.remove())
    markers.current = []
    if (!plan) return
    const bounds = new maplibregl.LngLatBounds()
    plan.routes.forEach((r) => r.geometry.forEach((c) => bounds.extend(c)))
    map.fitBounds(bounds, { padding: { top: 50, left: 50, right: 50, bottom: bottomPadding + 30 }, duration: 700 })

    const { origin, destination } = plan.request
    markers.current.push(
      new maplibregl.Marker({ color: '#0f172a', scale: 0.8 }).setLngLat([origin.lon, origin.lat]).addTo(map),
      new maplibregl.Marker({ color: '#be123c', scale: 0.8 }).setLngLat([destination.lon, destination.lat]).addTo(map),
    )
    for (const r of plan.routes) {
      // Label each route where it is furthest from the others, so labels don't stack.
      const others = plan.routes.filter((o) => o.id !== r.id).flatMap((o) => o.geometry)
      let best = r.geometry[Math.floor(r.geometry.length / 2)]
      let bestD = -1
      for (let i = Math.floor(r.geometry.length * 0.2); i < r.geometry.length * 0.8; i += 5) {
        const p = r.geometry[i]
        let d = Infinity
        for (let j = 0; j < others.length; j += 3) {
          const dx = p[0] - others[j][0]
          const dy = p[1] - others[j][1]
          d = Math.min(d, dx * dx + dy * dy)
        }
        if (d > bestD) {
          bestD = d
          best = p
        }
      }
      markers.current.push(
        new maplibregl.Marker({ element: pillElement(r, r.id === plan.recommended, () => live.current.onSelect(r.id)) })
          .setLngLat(best)
          .addTo(map),
      )
    }
  }, [plan, ready, bottomPadding])

  // Selection: restyle routes and checkpoints, show the selected route's stops.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    ;(map.getSource('routes') as GeoJSONSource).setData(plan ? routesFC(plan, selectedId) : empty())
    ;(map.getSource('checkpoints') as GeoJSONSource).setData(plan ? checkpointsFC(plan, selectedId) : empty())
    ;(map.getSource('stops') as GeoJSONSource).setData(stopsFC(plan?.routes.find((r) => r.id === selectedId)))
  }, [plan, selectedId, ready])

  // Heatmap: repaint the tiny per-cell image for the chosen hour and layer.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    const source = map.getSource('heat') as ImageSource
    if (!heat) {
      map.setLayoutProperty('heat', 'visibility', 'none')
      return
    }
    const { cols, rows, corners } = heat.grid
    let c = canvases.current
    if (!c || c.cells.width !== cols || c.cells.height !== rows) {
      const cells = document.createElement('canvas')
      cells.width = cols
      cells.height = rows
      const smooth = document.createElement('canvas')
      smooth.width = cols * UPSCALE
      smooth.height = rows * UPSCALE
      c = { cells, smooth, pixels: new ImageData(cols, rows) }
      canvases.current = c
    }
    // One pixel per grid cell, then a bilinear upscale in the browser so the
    // field blends smoothly between cells and fades out at the corridor edge.
    paintHour(c.pixels, heat, metric, hour)
    c.cells.getContext('2d')!.putImageData(c.pixels, 0, 0)
    const ctx = c.smooth.getContext('2d')!
    ctx.clearRect(0, 0, c.smooth.width, c.smooth.height)
    ctx.imageSmoothingEnabled = true
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(c.cells, 0, 0, c.smooth.width, c.smooth.height)
    source.updateImage({ image: c.smooth, coordinates: corners as maplibregl.Coordinates })
    map.setLayoutProperty('heat', 'visibility', 'visible')
  }, [heat, hour, metric, ready])

  // Truck position for the slider time.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    if (!truck) {
      truckMarker.current?.remove()
      truckMarker.current = null
      return
    }
    if (!truckMarker.current) {
      const el = document.createElement('div')
      el.className = 'truck'
      el.innerHTML =
        '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M3 6h11v9H3zM14 9h4l3 3v3h-7zM6.5 18.5a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3zm11 0a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3z"/></svg>'
      truckMarker.current = new maplibregl.Marker({ element: el }).setLngLat([truck.lon, truck.lat]).addTo(map)
    }
    truckMarker.current.setLngLat([truck.lon, truck.lat])
    truckMarker.current.getElement().classList.toggle('stopped', truck.state !== 'driving')
  }, [truck, ready])

  // Jump to a checkpoint picked in the table.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || !plan || !focus) return
    const route = plan.routes.find((r) => r.id === focus.routeId)
    const cp = route?.checkpoints[focus.index]
    if (!route || !cp) return
    map.easeTo({ center: [cp.lon, cp.lat], zoom: Math.max(map.getZoom(), 7), duration: 600 })
    popup.current!.setLngLat([cp.lon, cp.lat]).setHTML(checkpointHtml(route, cp)).addTo(map)
  }, [focus, plan, ready])

  return <div ref={container} className="map" role="region" aria-label="Route map" />
}
