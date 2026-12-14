"""Plan a trip: routes -> checkpoints -> weather at each ETA -> risk -> recommendation.

This module only orchestrates. The rules live in `routing.domain`, which has
no Django or network code and is unit-tested on its own.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from django.conf import settings
from django.core.cache import cache

from ..domain.alternatives import judge_variant, via_candidates
from ..domain.geometry import METERS_PER_MILE, LatLon, simplify
from ..domain.risk import RiskLevel, assess
from ..domain.route import RouteLine, sample_checkpoints
from ..domain.scoring import Candidate, attribute_miles, recommend, route_risk
from ..domain.timeline import HosRules, Stop, elapsed_at, plan_stops
from ..domain.weather import OutsideForecast, conditions_at
from ..providers import open_meteo, osrm
from ..providers.http import ProviderError

log = logging.getLogger(__name__)

ROUTE_IDS = "ABC"
HEATMAP_HOURS = 48
FORECAST_DAYS_AHEAD = 15  # Open-Meteo forecasts reach 16 days, counting today
DISPLAY_TOLERANCE_M = 30.0
PLAN_CACHE_SECONDS = 1800


class PlanError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class TripRequest:
    origin: LatLon
    destination: LatLon
    origin_label: str
    destination_label: str
    departure: datetime  # timezone-aware
    load_lb: float
    interval_mi: int
    hos: bool = True


# --- Routes -----------------------------------------------------------------


def find_routes(origin: LatLon, destination: LatLon) -> tuple[list[RouteLine], list[str]]:
    """Up to three distinct routes: OSRM alternatives first, then via-point variants."""
    raw = osrm.fetch_routes([origin, destination], alternatives=3)
    routes = [osrm.to_route_line(r, source="osrm") for r in raw[:3]]
    from_engine = len(routes)
    notes: list[str] = []
    if len(routes) >= 3:
        return routes, notes

    fastest = min(r.drive_s for r in routes)
    rejected: list[str] = []
    for via in via_candidates(origin, destination, routes[0]):
        if len(routes) >= 3:
            break
        try:
            candidate = osrm.to_route_line(osrm.fetch_routes([origin, via, destination])[0], source="via", via=via)
        except ProviderError as exc:
            log.info("via %s skipped: %s", via, exc.message)
            continue
        verdict = judge_variant(candidate, routes, fastest)
        log.info("via %s: %s", via, verdict.reason)
        if verdict.accepted:
            routes.append(candidate)
        else:
            rejected.append(verdict.reason)

    added = len(routes) - from_engine
    engine = f"OSRM returned {from_engine} route{'s' if from_engine != 1 else ''}"
    if added:
        notes.append(
            f"{engine}; {added} more {'was' if added == 1 else 'were'} built by routing through "
            "a via point beside the fastest route."
        )
    if len(routes) < 3:
        notes.append(
            f"{'No other' if not added else 'No further'} via-point variant stayed within 1.5x the fastest "
            f"driving time on different roads, so {len(routes)} option{'s are' if len(routes) != 1 else ' is'} shown."
        )
    return routes, notes


# --- Forecast window ----------------------------------------------------------


def forecast_window(departure: datetime, trip_end: datetime) -> tuple[date, date]:
    """Whole UTC days covering the trip and the 48-hour heatmap, plus one hour."""
    start = departure.astimezone(timezone.utc)
    end = max(trip_end, departure + timedelta(hours=HEATMAP_HOURS)).astimezone(timezone.utc) + timedelta(hours=1)
    today = datetime.now(timezone.utc).date()
    if end.date() > today + timedelta(days=FORECAST_DAYS_AHEAD):
        raise PlanError("This trip would end beyond the 16-day forecast. Choose an earlier departure.")
    return start.date(), end.date()


# --- Plan -------------------------------------------------------------------


@dataclass
class _RoutePlan:
    route_id: str
    line: RouteLine
    stops: list[Stop]
    samples: list
    etas: list[datetime]

    @property
    def trip_s(self) -> float:
        return elapsed_at(self.line.drive_s, self.stops) if self.line.drive_s else 0.0


def plan_trip(req: TripRequest) -> dict:
    routes, notes = find_routes(req.origin, req.destination)
    rules = HosRules() if req.hos else None

    plans: list[_RoutePlan] = []
    for route_id, line in zip(ROUTE_IDS, routes):
        stops = plan_stops(line.drive_s, rules)
        samples = sample_checkpoints(line, req.interval_mi)
        etas = [req.departure + timedelta(seconds=elapsed_at(s.drive_s, stops)) for s in samples]
        plans.append(_RoutePlan(route_id, line, stops, samples, etas))

    trip_end = max(req.departure + timedelta(seconds=p.trip_s) for p in plans)
    start_day, end_day = forecast_window(req.departure, trip_end)
    series = open_meteo.hourly_series((s.point for p in plans for s in p.samples), start_day, end_day)

    route_dicts = []
    candidates = []
    for p in plans:
        checkpoints, levels, positions = [], [], []
        for sample, eta in zip(p.samples, p.etas):
            try:
                cond = conditions_at(series[open_meteo.snap(sample.point)], eta)
            except OutsideForecast as exc:
                raise PlanError("Part of this trip falls outside the available forecast.") from exc
            a = assess(cond.wind_mph, cond.rain_in_hr, cond.snow_in_hr, req.load_lb)
            levels.append(a.level)
            positions.append(sample.distance_m / METERS_PER_MILE)
            checkpoints.append(
                {
                    "mile": round(sample.distance_m / METERS_PER_MILE, 1),
                    "lat": round(sample.point[0], 5),
                    "lon": round(sample.point[1], 5),
                    "eta": eta.isoformat(),
                    "wind_mph": cond.wind_mph,
                    "gust_mph": cond.gust_mph,
                    "rain_in_hr": cond.rain_in_hr,
                    "snow_in_hr": cond.snow_in_hr,
                    "temp_f": cond.temp_f,
                    "weather_code": cond.weather_code,
                    "level": int(a.level),
                    "level_label": a.level.label,
                    "wind_level": int(a.wind),
                    "rain_level": int(a.rain),
                    "snow_level": int(a.snow),
                    "wind_raised_by_load": a.wind_raised_by_load,
                    "reason": a.reason,
                }
            )
        total_mi = p.line.distance_m / METERS_PER_MILE
        miles = attribute_miles(positions, total_mi)
        for cp, mi in zip(checkpoints, miles):
            cp["miles"] = round(mi, 2)
        risk = route_risk(levels, miles)
        candidates.append(Candidate(p.route_id, risk, p.trip_s))
        route_dicts.append(_route_dict(p, req, total_mi, risk, checkpoints))

    rec = recommend(candidates)
    rank = {rid: i + 1 for i, rid in enumerate(rec.order)}
    for r in route_dicts:
        r["rank"] = rank[r["id"]]

    best = next(c for c in candidates if c.route_id == rec.best)
    warnings = []
    if best.risk.no_travel_miles > 0:
        warnings.append(
            "Every route passes through No Travel conditions at this departure time. "
            "Use the forecast slider to find a calmer window and depart later."
        )
    elif best.risk.severe_miles > 0:
        warnings.append(f"Even the recommended route has {best.risk.severe_miles:.0f} Severe miles. Consider a later departure.")

    notes.append(
        f"Truck times: OSRM car times capped at {settings.TRUCK_MAX_SPEED_MPH:.0f} mph"
        + ("; 30-min break after 8 h and 10-h rest after 11 h of driving (FMCSA)." if req.hos else "; no rest stops.")
    )

    plan_id = uuid.uuid4().hex
    cache.set(
        f"plan:{plan_id}",
        {
            "departure": req.departure,
            "load_lb": req.load_lb,
            "window": (start_day, end_day),
            "routes": [[(lat, lon) for lon, lat in r["geometry"]] for r in route_dicts],
        },
        PLAN_CACHE_SECONDS,
    )
    return {
        "plan_id": plan_id,
        "request": {
            "origin": {"label": req.origin_label, "lat": req.origin[0], "lon": req.origin[1]},
            "destination": {"label": req.destination_label, "lat": req.destination[0], "lon": req.destination[1]},
            "departure": req.departure.isoformat(),
            "load_lb": req.load_lb,
            "interval_mi": req.interval_mi,
            "hos": req.hos,
        },
        "routes": route_dicts,
        "recommended": rec.best,
        "order": rec.order,
        "explanation": rec.explanation,
        "warnings": warnings,
        "notes": notes,
        "levels": [{"level": int(level), "label": level.label, "key": level.key} for level in RiskLevel],
    }


def _timed_geometry(line: RouteLine, stops: list[Stop]) -> tuple[list[list[float]], list[int]]:
    """Simplified [lon, lat] line plus seconds-since-departure at each vertex.

    Each stop appears twice at the same place (arrival and departure time), so
    the UI can place the truck at any moment by interpolating between vertices.
    """
    coords: list[list[float]] = []
    times: list[int] = []

    def add(point: LatLon, t: float) -> None:
        coords.append([round(point[1], 5), round(point[0], 5)])
        times.append(round(t))

    pending = iter(stops)
    stop = next(pending, None)
    for i in simplify(line.coords, DISPLAY_TOLERANCE_M):
        drive = line.cum_drive_s[i]
        while stop is not None and stop.drive_s < drive:
            point, _ = line.at_drive_time(stop.drive_s)
            arrive = elapsed_at(stop.drive_s, stops)
            add(point, arrive)
            add(point, arrive + stop.duration_s)
            stop = next(pending, None)
        add(line.coords[i], elapsed_at(drive, stops))
    return coords, times


def _route_dict(p: _RoutePlan, req: TripRequest, total_mi: float, risk, checkpoints: list[dict]) -> dict:
    line = p.line
    geometry, geometry_t = _timed_geometry(line, p.stops)
    stops = []
    for stop in p.stops:
        point, dist = line.at_drive_time(stop.drive_s)
        start = req.departure + timedelta(seconds=elapsed_at(stop.drive_s, p.stops))
        stops.append(
            {
                "kind": stop.kind,
                "lat": round(point[0], 5),
                "lon": round(point[1], 5),
                "mile": round(dist / METERS_PER_MILE, 1),
                "start": start.isoformat(),
                "end": (start + timedelta(seconds=stop.duration_s)).isoformat(),
                "duration_s": stop.duration_s,
            }
        )
    return {
        "id": p.route_id,
        "label": f"Route {p.route_id}",
        "source": line.source,
        "via": [round(line.via[0], 5), round(line.via[1], 5)] if line.via else None,
        "roads": line.road_names,
        "distance_mi": round(total_mi, 1),
        "drive_s": round(line.drive_s),
        "trip_s": round(p.trip_s),
        "arrival": (req.departure + timedelta(seconds=p.trip_s)).isoformat(),
        "geometry": geometry,
        "geometry_t": geometry_t,
        "checkpoints": checkpoints,
        "stops": stops,
        "risk": {
            "miles": {level.key: round(risk.miles[level], 1) for level in RiskLevel},
            "average": round(risk.average, 2),
            "max_level": int(risk.max_level),
            "max_label": risk.max_level.label,
        },
    }
