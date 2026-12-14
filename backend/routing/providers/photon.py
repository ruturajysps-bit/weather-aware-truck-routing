"""Place search from Photon (https://photon.komoot.io), an OpenStreetMap geocoder.

Photon allows search-as-you-type, unlike Nominatim's public server. The UI
waits until the user pauses typing and results are cached for a day.
"""

from __future__ import annotations

import re

from django.conf import settings
from django.core.cache import cache

from .http import get_json

# Bias results toward the continental US without excluding anywhere else.
US_CENTRE = {"lat": "39.8", "lon": "-98.6", "location_bias_scale": "0.3"}
COORDS = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*$")


def search(query: str, limit: int = 6) -> list[dict]:
    query = query.strip()
    m = COORDS.match(query)
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            return [{"label": f"{lat:.5f}, {lon:.5f}", "lat": lat, "lon": lon}]
    key = f"photon:v1:{limit}:{query.lower()}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    params = {"q": query, "limit": str(limit), "lang": "en", **US_CENTRE}
    data = get_json(f"{settings.PHOTON_BASE_URL}/api/", params, timeout=10, service="place search")
    results = []
    seen = set()
    for feature in data.get("features", []):
        props = feature.get("properties", {})
        lon, lat = feature["geometry"]["coordinates"]
        label = _label(props)
        if label in seen:
            continue
        seen.add(label)
        results.append({"label": label, "lat": lat, "lon": lon})
    cache.set(key, results, settings.GEOCODE_CACHE_SECONDS)
    return results


def _label(p: dict) -> str:
    name = p.get("name") or " ".join(x for x in (p.get("housenumber"), p.get("street")) if x)
    parts = [name, p.get("city") if p.get("city") != name else None, p.get("state"), p.get("countrycode")]
    return ", ".join(x for x in parts if x)
