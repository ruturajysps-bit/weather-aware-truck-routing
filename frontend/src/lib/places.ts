import type { Place } from '../types'

/** Photon (OpenStreetMap) place search, called straight from the browser. */
export const PHOTON_URL = 'https://photon.komoot.io/api/'

// Bias results toward the continental US without excluding anywhere else.
export const PHOTON_PARAMS = { limit: '6', lang: 'en', lat: '39.8', lon: '-98.6', location_bias_scale: '0.3' }

const COORDS = /^\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*$/

/** "39.74, -104.99" typed into a place box becomes that point, with no lookup. */
export function parseCoords(q: string): Place | null {
  const m = COORDS.exec(q)
  if (!m) return null
  const lat = Number(m[1])
  const lon = Number(m[2])
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return null
  return { label: `${lat.toFixed(5)}, ${lon.toFixed(5)}`, lat, lon }
}

interface PhotonFeature {
  geometry: { coordinates: [number, number] }
  properties: Record<string, string | undefined>
}

export function photonLabel(p: PhotonFeature['properties']): string {
  const name = p.name || [p.housenumber, p.street].filter(Boolean).join(' ')
  return [name, p.city !== name ? p.city : undefined, p.state, p.countrycode].filter(Boolean).join(', ')
}

/** Photon features as places, dropping results that would look the same in the list. */
export function photonPlaces(features: PhotonFeature[]): Place[] {
  const seen = new Set<string>()
  const places: Place[] = []
  for (const f of features) {
    const label = photonLabel(f.properties ?? {})
    if (!label || seen.has(label)) continue
    seen.add(label)
    const [lon, lat] = f.geometry.coordinates
    places.push({ label, lat, lon })
  }
  return places
}
