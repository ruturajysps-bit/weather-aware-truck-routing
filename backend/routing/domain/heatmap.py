"""The grid behind the weather heatmap.

The grid is regular in Web Mercator (the map's projection), not in lat/lon,
so the browser can stretch it over the map as one image and every cell lands
exactly where it belongs. Only cells within `buffer_m` of a route ("the trip
corridor") get a forecast; the rest stay transparent.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from .geometry import EARTH_RADIUS_M, LatLon, lat_from_mercator_y, mercator_y, resample

DEFAULT_BUFFER_M = 40_000.0
MAX_CELLS_ACROSS = 32  # longest side of the grid, in cells
MIN_CELL_M = 10_000.0  # finer than this adds API calls without new detail


@dataclass(frozen=True)
class Grid:
    west: float
    east: float
    south: float
    north: float
    cols: int
    rows: int
    cells: list[tuple[int, LatLon]]  # (row * cols + col, centre) for corridor cells only

    @property
    def corners(self) -> list[list[float]]:
        """[lon, lat] corners in the order MapLibre wants: TL, TR, BR, BL."""
        return [[self.west, self.north], [self.east, self.north], [self.east, self.south], [self.west, self.south]]


def corridor_grid(routes: Sequence[Sequence[LatLon]], buffer_m: float = DEFAULT_BUFFER_M) -> Grid:
    points = [p for route in routes for p in route]
    if not points:
        raise ValueError("no route points")
    lat_pad = math.degrees(buffer_m / EARTH_RADIUS_M)
    mid_lat = (min(p[0] for p in points) + max(p[0] for p in points)) / 2
    lon_pad = lat_pad / max(0.2, math.cos(math.radians(mid_lat)))
    south = max(-84.0, min(p[0] for p in points) - lat_pad)
    north = min(84.0, max(p[0] for p in points) + lat_pad)
    west = max(-180.0, min(p[1] for p in points) - lon_pad)
    east = min(180.0, max(p[1] for p in points) + lon_pad)

    # Work in normalised Mercator units (radians of longitude).
    x0, x1 = math.radians(west), math.radians(east)
    y0, y1 = mercator_y(south), mercator_y(north)
    # Ground size of one Mercator unit near the middle of the box.
    metres_per_unit = EARTH_RADIUS_M * math.cos(math.radians(mid_lat))
    min_cell = MIN_CELL_M / metres_per_unit
    cell = max((x1 - x0) / MAX_CELLS_ACROSS, (y1 - y0) / MAX_CELLS_ACROSS, min_cell)
    cols = max(1, math.ceil((x1 - x0) / cell))
    rows = max(1, math.ceil((y1 - y0) / cell))
    # Grow the box to whole cells so the image has square pixels.
    x1 = x0 + cols * cell
    y0 = y1 - rows * cell
    east = math.degrees(x1)
    south = lat_from_mercator_y(y0)

    def centre(r: int, c: int) -> LatLon:
        x = x0 + (c + 0.5) * cell
        y = y1 - (r + 0.5) * cell
        return (lat_from_mercator_y(y), math.degrees(x))

    # Keep the corridor at least about two cells wide on very long trips.
    buffer_m = max(buffer_m, 0.9 * cell * metres_per_unit)

    # Mark cells near any route: walk each route and flag the cells around it.
    active: set[tuple[int, int]] = set()
    step_m = min(buffer_m / 2, cell * metres_per_unit / 2)
    for route in routes:
        for lat, lon in resample(list(route), step_m):
            cx = (math.radians(lon) - x0) / cell
            cy = (y1 - mercator_y(lat)) / cell
            # Buffer in cells at this latitude (Mercator stretches with 1/cos(lat)).
            reach = buffer_m / (EARTH_RADIUS_M * math.cos(math.radians(lat))) / cell
            r_lo, r_hi = int(math.floor(cy - reach)), int(math.floor(cy + reach))
            c_lo, c_hi = int(math.floor(cx - reach)), int(math.floor(cx + reach))
            for r in range(max(0, r_lo), min(rows - 1, r_hi) + 1):
                for c in range(max(0, c_lo), min(cols - 1, c_hi) + 1):
                    if (r + 0.5 - cy) ** 2 + (c + 0.5 - cx) ** 2 <= reach**2:
                        active.add((r, c))
    cells = [(r * cols + c, centre(r, c)) for r, c in sorted(active)]
    return Grid(west=west, east=east, south=south, north=north, cols=cols, rows=rows, cells=cells)
