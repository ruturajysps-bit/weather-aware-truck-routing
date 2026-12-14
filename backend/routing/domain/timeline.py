"""When the truck reaches each point of a route.

Two corrections turn the routing engine's car times into truck times:

1. Speed cap. The OSRM car profile drives at the posted limit, often 70-80 mph
   on interstates. Trucks are slower (speed governors, truck limits), so no
   stretch is driven faster than `max_speed_mph` (65 by default).
2. Hours of service (optional, on by default). US FMCSA rules for
   property-carrying drivers: a 30-minute break after 8 hours of driving and a
   10-hour rest after 11 hours of driving. Without these, a 1,500-mile trip
   would look like 23 hours of non-stop driving and the weather at later
   checkpoints would be sampled for the wrong time of day.

   Simplifications: the trip starts with a fresh driver; there is no on-duty
   time other than driving (so the 14-hour window is never the limit:
   8 h + 0.5 h + 3 h = 11.5 h); the 60/70-hour weekly limit is not modelled.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .geometry import METERS_PER_MILE

HOUR = 3600.0


def truck_durations(distances_m: Sequence[float], car_durations_s: Sequence[float], max_speed_mph: float) -> list[float]:
    """Per-segment truck driving time: the car time, but never faster than the cap."""
    max_mps = max_speed_mph * METERS_PER_MILE / HOUR
    return [max(car, dist / max_mps) for dist, car in zip(distances_m, car_durations_s)]


@dataclass(frozen=True)
class HosRules:
    break_after_s: float = 8 * HOUR
    break_s: float = 0.5 * HOUR
    shift_drive_s: float = 11 * HOUR
    rest_s: float = 10 * HOUR


@dataclass(frozen=True)
class Stop:
    kind: str  # "break" (30 min) or "rest" (10 h)
    drive_s: float  # cumulative driving time when the stop begins
    duration_s: float


def plan_stops(total_drive_s: float, rules: HosRules | None = HosRules()) -> list[Stop]:
    """Breaks and rests needed to drive `total_drive_s`. None means no HOS stops."""
    if rules is None:
        return []
    stops: list[Stop] = []
    shift_start = 0.0
    while True:
        brk = shift_start + rules.break_after_s
        rest = shift_start + rules.shift_drive_s
        if rules.break_after_s < rules.shift_drive_s and brk < total_drive_s:
            stops.append(Stop("break", brk, rules.break_s))
        if rest < total_drive_s:
            stops.append(Stop("rest", rest, rules.rest_s))
        else:
            break
        shift_start = rest
    return stops


def elapsed_at(drive_s: float, stops: Sequence[Stop]) -> float:
    """Wall-clock seconds since departure when the truck has driven `drive_s`.

    A point reached exactly when a stop is due is reached *before* the stop.
    """
    return drive_s + sum(s.duration_s for s in stops if s.drive_s < drive_s)
