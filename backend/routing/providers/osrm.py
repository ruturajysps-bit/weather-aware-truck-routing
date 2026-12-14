"""Routes from OSRM (https://project-osrm.org).

The public demo server only has a car profile, so we route as a car and turn
the times into truck times afterwards (see domain/timeline.py). Its usage
policy allows at most one request per second, which `_throttle` enforces
for this process.
"""

from __future__ import annotations

import threading
import time

from django.conf import settings
from django.core.cache import cache

from ..domain.geometry import LatLon
from ..domain.route import RouteLine, build_route_line
from .http import ProviderError, get_json

_lock = threading.Lock()
_last_call = 0.0


def _throttle() -> None:
    global _last_call
    with _lock:
        wait = settings.OSRM_MIN_INTERVAL_S - (time.monotonic() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.monotonic()


def _fmt(p: LatLon) -> str:
    return f"{p[1]:.5f},{p[0]:.5f}"  # OSRM wants lon,lat


def fetch_routes(waypoints: list[LatLon], *, alternatives: int = 0) -> list[dict]:
    """Raw OSRM routes through the waypoints (cached for an hour)."""
    coords = ";".join(_fmt(p) for p in waypoints)
    key = f"osrm:v1:{coords}:{alternatives}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    params = {
        "overview": "full",
        "geometries": "geojson",
        "annotations": "duration,distance",
        "steps": "true",  # needed for the road-name summary of each leg
        "alternatives": str(alternatives) if alternatives else "false",
    }
    _throttle()
    data = get_json(f"{settings.OSRM_BASE_URL}/route/v1/driving/{coords}", params, timeout=30, service="routing")
    if data.get("code") != "Ok":
        if data.get("code") in {"NoRoute", "NoSegment"}:
            raise ProviderError("No drivable route was found between these places.", status=400)
        raise ProviderError(f"The routing service answered: {data.get('message') or data.get('code')}.")
    routes = [_slim(r) for r in data["routes"]]
    cache.set(key, routes, settings.ROUTE_CACHE_SECONDS)
    return routes


def _slim(route: dict) -> dict:
    """Keep only what we use, so the cache stays small."""
    seg_m: list[float] = []
    seg_s: list[float] = []
    for leg in route["legs"]:
        seg_m.extend(leg["annotation"]["distance"])
        seg_s.extend(leg["annotation"]["duration"])
    names = [leg.get("summary", "") for leg in route["legs"] if leg.get("summary")]
    return {
        "coords": [(lat, lon) for lon, lat in route["geometry"]["coordinates"]],
        "segment_m": seg_m,
        "segment_s": seg_s,
        "duration_s": route["duration"],
        "distance_m": route["distance"],
        "road_names": ", ".join(dict.fromkeys(", ".join(names).split(", "))) if names else "",
    }


def to_route_line(raw: dict, *, source: str, via: LatLon | None = None) -> RouteLine:
    """Multi-leg routes share each join point once, so there is one segment per vertex gap."""
    return build_route_line(
        raw["coords"],
        raw["segment_m"],
        raw["segment_s"],
        raw["duration_s"],
        settings.TRUCK_MAX_SPEED_MPH,
        road_names=raw["road_names"],
        via=via,
        source=source,
    )
