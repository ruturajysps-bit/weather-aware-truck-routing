"""Hourly forecasts from Open-Meteo (https://open-meteo.com).

Cost control: points are snapped to a 0.1 degree grid (about 7 miles, finer
than the forecast models themselves), duplicates are merged, cached cells are
reused for 30 minutes, and the rest are fetched 100 locations per request,
a few requests in parallel. Units are asked for in mph, inches and degrees F,
so nothing needs converting here.

Browser relay: free hosts share one outgoing IP between many apps, and
Open-Meteo's free tier limits requests per IP, so on a host like Render the
server is often answered with HTTP 429. When that happens `hourly_series`
raises `WeatherNeeded`; the API answers 503 with the exact requests to make
(`relay_request`), the browser makes them from its own IP, posts the results
back (`store_relayed`), and retries. Only cells the server asked for, under a
one-time token, are accepted, and every value is range-checked. The server
still does all the parsing, interpolation and risk scoring.
"""

from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from typing import Iterable

from django.conf import settings
from django.core.cache import cache

from ..domain.geometry import LatLon
from ..domain.weather import HourlySeries
from .http import ProviderError, RateLimited, get_json

log = logging.getLogger(__name__)

HOURLY_VARS = ("wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall", "temperature_2m", "weather_code")
SNAP_DEG = 0.1
BATCH = 100
PARALLEL = 4
RELAY_URL = "https://api.open-meteo.com/v1/forecast"  # the free API, whatever OPEN_METEO_BASE_URL says
RELAY_SECONDS = 600
# Physically possible ranges; relayed values outside them are rejected.
LIMITS = {
    "wind_mph": (0.0, 250.0),
    "gust_mph": (0.0, 300.0),
    "rain_in": (0.0, 30.0),
    "snow_in": (0.0, 60.0),
    "temp_f": (-130.0, 150.0),
}


class WeatherNeeded(Exception):
    """Open-Meteo is rate-limiting this server; these cells must come from the browser relay."""

    def __init__(self, cells: list[LatLon], start: date, end: date):
        super().__init__(f"{len(cells)} weather cells needed")
        self.cells, self.start, self.end = cells, start, end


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
    limited: list[LatLon] = []
    if missing:
        batches = [missing[i : i + BATCH] for i in range(0, len(missing), BATCH)]

        def fetch(batch: list[LatLon]) -> dict[LatLon, HourlySeries]:
            try:
                return _fetch(batch, start, end)
            except RateLimited:
                limited.extend(batch)
                return {}

        with ThreadPoolExecutor(max_workers=min(PARALLEL, len(batches))) as pool:
            for fetched in pool.map(fetch, batches):
                result.update(fetched)
                cache.set_many({keys[c]: s for c, s in fetched.items()}, settings.WEATHER_CACHE_SECONDS)
    log.info(
        "weather: %d cells, %d from cache, %d fetched, %d rate-limited",
        len(cells), len(cells) - len(missing), len(missing) - len(limited), len(limited),
    )
    if limited:
        raise WeatherNeeded(limited, start, end)
    return result


def _params(cells: list[LatLon], start: date, end: date) -> dict[str, str]:
    return {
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


def _fetch(cells: list[LatLon], start: date, end: date) -> dict[LatLon, HourlySeries]:
    params = _params(cells, start, end)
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


def relay_request(needed: WeatherNeeded) -> dict:
    """What the browser should fetch: one Open-Meteo request per batch, plus a one-time token."""
    token = uuid.uuid4().hex
    cache.set(
        f"omrelay:{token}",
        {"cells": needed.cells, "start": needed.start.isoformat(), "end": needed.end.isoformat()},
        RELAY_SECONDS,
    )
    batches = [needed.cells[i : i + BATCH] for i in range(0, len(needed.cells), BATCH)]
    return {"token": token, "url": RELAY_URL, "batches": [_params(b, needed.start, needed.end) for b in batches]}


def store_relayed(token: str, items: list) -> int:
    """Check and cache forecasts the browser fetched for `token`. Returns the number of cells stored.

    `items` are Open-Meteo's location objects, all batches joined, in request order.
    """
    pending = cache.get(f"omrelay:{token}")
    if pending is None:
        raise ProviderError("This weather request has expired. Please plan the trip again.", status=404)
    cells = [tuple(c) for c in pending["cells"]]
    start, end = date.fromisoformat(pending["start"]), date.fromisoformat(pending["end"])
    if not isinstance(items, list) or len(items) != len(cells):
        raise ProviderError(f"Expected forecasts for {len(cells)} locations.", status=400)
    t0 = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
    hours = ((end - start).days + 1) * 24
    series: dict[LatLon, HourlySeries] = {}
    for cell, item in zip(cells, items):
        try:
            s = parse_series(item["hourly"])
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ProviderError("The weather data could not be read.", status=400) from exc
        if s.start != t0 or not _plausible(s, hours):
            raise ProviderError("The weather data does not match the request.", status=400)
        series[cell] = s
    cache.set_many({_key(c, start, end): s for c, s in series.items()}, settings.WEATHER_CACHE_SECONDS)
    cache.delete(f"omrelay:{token}")
    log.info("weather relay: stored %d cells", len(series))
    return len(series)


def _plausible(s: HourlySeries, hours: int) -> bool:
    if len(s.weather_code) != hours:
        return False
    for name, (lo, hi) in LIMITS.items():
        values = getattr(s, name)
        if len(values) != hours or not all(lo <= v <= hi for v in values):
            return False
    return True
