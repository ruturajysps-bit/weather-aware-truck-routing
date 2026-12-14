"""Small geometry helpers. Coordinates are (lat, lon) in degrees unless noted."""

from __future__ import annotations

import math
from bisect import bisect_left
from typing import Iterable, Sequence

EARTH_RADIUS_M = 6_371_008.8
METERS_PER_MILE = 1609.344
WEB_MERCATOR_MAX_LAT = 85.05112878

LatLon = tuple[float, float]


def haversine_m(a: LatLon, b: LatLon) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def destination_point(start: LatLon, bearing_deg: float, distance_m: float) -> LatLon:
    """Point reached from `start` after `distance_m` along an initial bearing."""
    lat1, lon1 = map(math.radians, start)
    brg = math.radians(bearing_deg)
    d = distance_m / EARTH_RADIUS_M
    lat2 = math.asin(math.sin(lat1) * math.cos(d) + math.cos(lat1) * math.sin(d) * math.cos(brg))
    lon2 = lon1 + math.atan2(math.sin(brg) * math.sin(d) * math.cos(lat1), math.cos(d) - math.sin(lat1) * math.sin(lat2))
    return (math.degrees(lat2), (math.degrees(lon2) + 540) % 360 - 180)


def initial_bearing(a: LatLon, b: LatLon) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    y = math.sin(lon2 - lon1) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def cumulative(values: Iterable[float]) -> list[float]:
    """[0, v0, v0+v1, ...]: running totals with a leading zero."""
    out = [0.0]
    for v in values:
        out.append(out[-1] + v)
    return out


def interpolate_at(cum: Sequence[float], target: float) -> tuple[int, float]:
    """Find segment i and fraction t so that cum[i] + t*(cum[i+1]-cum[i]) == target."""
    if target <= cum[0]:
        return 0, 0.0
    if target >= cum[-1]:
        return len(cum) - 2, 1.0
    i = bisect_left(cum, target) - 1
    i = max(0, min(i, len(cum) - 2))
    span = cum[i + 1] - cum[i]
    return i, (target - cum[i]) / span if span > 0 else 0.0


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def lerp_point(a: LatLon, b: LatLon, t: float) -> LatLon:
    return (lerp(a[0], b[0], t), lerp(a[1], b[1], t))


def resample(points: Sequence[LatLon], step_m: float) -> list[LatLon]:
    """Points every `step_m` along a polyline (first and last point included)."""
    if len(points) < 2:
        return list(points)
    cum = cumulative(haversine_m(a, b) for a, b in zip(points, points[1:]))
    total = cum[-1]
    count = max(1, int(total // step_m))
    out = []
    for k in range(count + 1):
        i, t = interpolate_at(cum, min(k * step_m, total))
        out.append(lerp_point(points[i], points[i + 1], t))
    if out[-1] != points[-1]:
        out.append(points[-1])
    return out


def simplify(points: Sequence[LatLon], tolerance_m: float) -> list[int]:
    """Douglas-Peucker on a local flat projection. Returns the indices to keep."""
    n = len(points)
    if n <= 2:
        return list(range(n))
    lat0 = math.radians(sum(p[0] for p in points) / n)
    kx = EARTH_RADIUS_M * math.cos(lat0) * math.pi / 180
    ky = EARTH_RADIUS_M * math.pi / 180
    xy = [(p[1] * kx, p[0] * ky) for p in points]
    keep = [False] * n
    keep[0] = keep[-1] = True
    tol2 = tolerance_m * tolerance_m
    stack = [(0, n - 1)]
    while stack:
        first, last = stack.pop()
        ax, ay = xy[first]
        bx, by = xy[last]
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        best_d2, best_i = -1.0, -1
        for i in range(first + 1, last):
            px, py = xy[i]
            if seg2 == 0:
                d2 = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
                d2 = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
            if d2 > best_d2:
                best_d2, best_i = d2, i
        if best_d2 > tol2:
            keep[best_i] = True
            stack.append((first, best_i))
            stack.append((best_i, last))
    return [i for i, k in enumerate(keep) if k]


class PointIndex:
    """Grid hash of points for fast "is anything within r metres?" checks."""

    def __init__(self, points: Iterable[LatLon], cell_deg: float = 0.02):
        self.cell = cell_deg
        self.buckets: dict[tuple[int, int], list[LatLon]] = {}
        for p in points:
            self.buckets.setdefault(self._key(p), []).append(p)

    def _key(self, p: LatLon) -> tuple[int, int]:
        return (int(math.floor(p[0] / self.cell)), int(math.floor(p[1] / self.cell)))

    def near(self, p: LatLon, radius_m: float) -> bool:
        # Pick a search box wide enough for the radius at this latitude.
        lat_cells = int(math.ceil(radius_m / 111_000 / self.cell))
        lon_cells = int(math.ceil(radius_m / (111_000 * max(0.1, math.cos(math.radians(p[0])))) / self.cell))
        ki, kj = self._key(p)
        for di in range(-lat_cells, lat_cells + 1):
            for dj in range(-lon_cells, lon_cells + 1):
                for q in self.buckets.get((ki + di, kj + dj), ()):
                    if haversine_m(p, q) <= radius_m:
                        return True
        return False


def overlap_fraction(a: Sequence[LatLon], b: Sequence[LatLon], tolerance_m: float = 300.0) -> float:
    """Share of polyline `a` that runs within `tolerance_m` of polyline `b`."""
    a_pts = resample(a, 1000.0)
    index = PointIndex(resample(b, 200.0))
    if not a_pts:
        return 0.0
    return sum(1 for p in a_pts if index.near(p, tolerance_m)) / len(a_pts)


def has_backtrack(points: Sequence[LatLon], min_gap_m: float = 3000.0, radius_m: float = 120.0) -> bool:
    """True if the route comes back to a place it already passed (a U-turn spur).

    Routes forced through a via point sometimes drive up a side road and back.
    We sample every 500 m and look for two samples far apart along the route
    but almost on top of each other.
    """
    step = 500.0
    pts = resample(points, step)
    gap = int(min_gap_m // step)
    cell = 0.01
    buckets: dict[tuple[int, int], list[int]] = {}
    for idx, p in enumerate(pts):
        key = (int(math.floor(p[0] / cell)), int(math.floor(p[1] / cell)))
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for j in buckets.get((key[0] + di, key[1] + dj), ()):
                    if idx - j > gap and haversine_m(p, pts[j]) <= radius_m:
                        return True
        buckets.setdefault(key, []).append(idx)
    return False


def mercator_y(lat: float) -> float:
    lat = max(-WEB_MERCATOR_MAX_LAT, min(WEB_MERCATOR_MAX_LAT, lat))
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def lat_from_mercator_y(y: float) -> float:
    return math.degrees(2 * math.atan(math.exp(y)) - math.pi / 2)
