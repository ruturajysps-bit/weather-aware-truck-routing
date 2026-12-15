import { describe, expect, it } from 'vitest'
import { parseCoords, photonLabel, photonPlaces, photonQuery } from './places'

describe('place search helpers', () => {
  it('turns typed coordinates into a place and rejects impossible ones', () => {
    expect(parseCoords(' 39.7392, -104.9903 ')).toEqual({ label: '39.73920, -104.99030', lat: 39.7392, lon: -104.9903 })
    expect(parseCoords('95, 10')).toBeNull()
    expect(parseCoords('Denver')).toBeNull()
  })

  it('searches the continental US and leaves rivers and parks out', () => {
    const params = photonQuery('North Platte')
    expect(params.get('q')).toBe('North Platte')
    expect(params.get('bbox')).toBe('-125,24,-66,50')
    expect(params.getAll('layer')).toContain('city')
    expect(params.getAll('layer')).not.toContain('other')
    expect(params.has('lat')).toBe(false)
  })

  it('labels Photon results like the server does and drops look-alikes', () => {
    expect(photonLabel({ name: 'Denver', city: 'Denver', state: 'Colorado', countrycode: 'US' })).toBe(
      'Denver, Colorado, US',
    )
    expect(photonLabel({ housenumber: '12', street: 'Main St', city: 'Austin', state: 'Texas' })).toBe(
      '12 Main St, Austin, Texas',
    )
    const feature = (lon: number, lat: number) => ({
      geometry: { coordinates: [lon, lat] as [number, number] },
      properties: { name: 'Springfield', state: 'Illinois', countrycode: 'US' },
    })
    expect(photonPlaces([feature(-89.65, 39.8), feature(-89.6, 39.78)])).toEqual([
      { label: 'Springfield, Illinois, US', lat: 39.8, lon: -89.65 },
    ])
  })
})
