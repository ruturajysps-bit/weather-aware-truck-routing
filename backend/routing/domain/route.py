"""A route as a polyline with distance and truck driving time at every vertex."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from .geometry import METERS_PER_MILE, LatLon, cumulative, interpolate_at, lerp, lerp_point
from .timeline import truck_durations


@dataclass
class RouteLine:
    coords: list[LatLon]
    cum_m: list[float]  # distance from the start at each vertex
    cum_drive_s: list[float]  # truck driving time from the start at each vertex
    road_names: str = ""
    via: LatLon | None = None
    source: str = "osrm"  # "osrm" alternative or "via" variant
    car_duration_s: float = 0.0
    extra: dict = field(default_factory=dict)

    @property
    def distance_m(self) -> float:
        return self.cum_m[-1]

    @property
    def drive_s(self) -> float:
        return self.cum_drive_s[-1]

    def at_distance(self, distance_m: float) -> tuple[LatLon, float]:
        """Position and driving time at a distance along the route."""
        i, t = interpolate_at(self.cum_m, distance_m)
        return lerp_point(self.coords[i], self.coords[i + 1], t), lerp(self.cum_drive_s[i], self.cum_drive_s[i + 1], t)

    def at_drive_time(self, drive_s: float) -> tuple[LatLon, float]:
        """Position and distance once the truck has driven `drive_s` seconds."""
        i, t = interpolate_at(self.cum_drive_s, drive_s)
        return lerp_point(self.coords[i], self.coords[i + 1], t), lerp(self.cum_m[i], self.cum_m[i + 1], t)


def build_route_line(
    coords: Sequence[LatLon],
    segment_m: Sequence[float],
    segment_car_s: Sequence[float],
    total_car_s: float,
    max_speed_mph: float,
    **meta,
) -> RouteLine:
    """Combine engine output into a RouteLine with truck times.

    The engine's per-segment times leave out turn penalties, so they add up to
    slightly less than its route total; we scale them up to match first.
    """
    if len(coords) != len(segment_m) + 1 or len(segment_m) != len(segment_car_s):
        raise ValueError("expected one distance and one duration per segment")
    seg_sum = sum(segment_car_s)
    scale = total_car_s / seg_sum if seg_sum > 0 and total_car_s > 0 else 1.0
    car = [s * scale for s in segment_car_s]
    truck = truck_durations(segment_m, car, max_speed_mph)
    return RouteLine(
        coords=list(coords),
        cum_m=cumulative(segment_m),
        cum_drive_s=cumulative(truck),
        car_duration_s=total_car_s,
        **meta,
    )


@dataclass(frozen=True)
class Sample:
    distance_m: float
    point: LatLon
    drive_s: float


def sample_checkpoints(line: RouteLine, interval_mi: float) -> list[Sample]:
    """Checkpoints at mile 0, every `interval_mi` miles, and at the destination.

    A regular checkpoint within one mile of the destination is skipped so the
    last two checkpoints don't sit on top of each other.
    """
    step = interval_mi * METERS_PER_MILE
    total = line.distance_m
    samples = []
    k = 0
    while k * step < total - METERS_PER_MILE or k == 0:
        d = min(k * step, total)
        point, drive = line.at_distance(d)
        samples.append(Sample(d, point, drive))
        k += 1
        if d >= total:
            return samples
    point, drive = line.at_distance(total)
    samples.append(Sample(total, point, drive))
    return samples
