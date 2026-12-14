"""Hourly forecasts from Open-Meteo (https://open-meteo.com).

Cost control: points are snapped to a 0.1 degree grid (about 7 miles, finer
than the forecast models themselves), duplicates are merged, cached cells are
reused for 30 minutes, and the rest are fetched 100 locations per request,
a few requests in parallel. Units are asked for in mph, inches and degrees F,
so nothing needs converting here.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from typing import Iterable

from django.conf import settings
from django.core.cache import cache

from ..domain.geometry import LatLon
from ..domain.weather import HourlySeries
from .http import get_json

log = logging.getLogger(__name__)

HOURLY_VARS = ("wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall", "temperature_2m", "weather_code")
SNAP_DEG = 0.1
BATCH = 100
PARALLEL = 4


def snap(p: LatLon, step: float = SNAP_DEG) -> LatLon:
    return (round(round(p[0] / step) * step, 2), round(round(p[1] / step) * step, 2))


def _key(cell: LatLon, start: date, end: date) -> str:
    return f"om:v1:{cell[0]:.2f},{cell[1]:.2f}:{start.isoformat()}:{end.isoformat()}"


def hourly_series(points: Iterable[LatLon], start: date, end: date) -> dict[LatLon, HourlySeries]:
    """Forecast series for each snapped cell, whole UTC days from `start` to `end`.

    Look results up with `snap(point)`.
    """
    cells = list(dict.fromkeys(snap(p) for p in points))
    keys = {cell: _key(cell, start, end) for cell in cells}
    found = cache.get_many(list(keys.values()))
    result = {cell: found[k] for cell, k in keys.items() if k in found}
    missing = [cell for cell in cells if cell not in result]
    if missing:
        batches = [missing[i : i + BATCH] for i in range(0, len(missing), BATCH)]
        with ThreadPoolExecutor(max_workers=min(PARALLEL, len(batches))) as pool:
            for fetched in pool.map(lambda b: _fetch(b, start, end), batches):
                result.update(fetched)
                cache.set_many({keys[c]: s for c, s in fetched.items()}, settings.WEATHER_CACHE_SECONDS)
    log.info("weather: %d cells, %d from cache, %d fetched", len(cells), len(cells) - len(missing), len(missing))
    return result


def _fetch(cells: list[LatLon], start: date, end: date) -> dict[LatLon, HourlySeries]:
    params = {
        "latitude": ",".join(f"{c[0]:.2f}" for c in cells),
        "longitude": ",".join(f"{c[1]:.2f}" for c in cells),
        "hourly": ",".join(HOURLY_VARS),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "temperature_unit": "fahrenheit",
        "timezone": "GMT",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
    }
    base = settings.OPEN_METEO_BASE_URL
    if settings.OPEN_METEO_API_KEY:
        params["apikey"] = settings.OPEN_METEO_API_KEY
    data = get_json(f"{base}/v1/forecast", params, timeout=30, service="weather")
    items = data if isinstance(data, list) else [data]
    if len(items) != len(cells):
        raise ValueError(f"asked for {len(cells)} locations, got {len(items)}")
    # Results come back in request order, so we pair them with our own cell
    # keys rather than the model grid point Open-Meteo reports back.
    return {cell: parse_series(item["hourly"]) for cell, item in zip(cells, items)}


def parse_series(hourly: dict) -> HourlySeries:
    start = datetime.fromisoformat(hourly["time"][0]).replace(tzinfo=timezone.utc)

    def nums(name: str) -> list[float]:
        values = hourly.get(name) or [None] * len(hourly["time"])
        return [float(v) if v is not None else 0.0 for v in values]

    rain = [r + s for r, s in zip(nums("rain"), nums("showers"))]
    return HourlySeries(
        start=start,
        wind_mph=nums("wind_speed_10m"),
        gust_mph=nums("wind_gusts_10m"),
        rain_in=rain,
        snow_in=nums("snowfall"),
        temp_f=nums("temperature_2m"),
        weather_code=[int(v) for v in nums("weather_code")],
    )
