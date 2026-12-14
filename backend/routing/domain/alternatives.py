"""Getting to three route options when the routing engine returns fewer.

OSRM's alternative search often finds only one or two routes on long trips.
To reach three, we ask for the route through a via point placed to the side
of the fastest route (beside its midpoint, then beside the points a quarter
and three quarters of the way along) and keep a variant only if it is a
real, different, sensible option:

- it shares at most 80% of its length with any route we already have
  (checked both ways, so "the same route plus a detour" is rejected),
- it takes at most 1.5x the fastest route's driving time,
- it never doubles back on itself (a via point on a side road makes the
  engine drive up that road and back).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .geometry import LatLon, destination_point, has_backtrack, haversine_m, initial_bearing, overlap_fraction
from .route import RouteLine

MAX_OVERLAP = 0.8
MAX_DETOUR = 1.5
MIN_OFFSET_M = 8_000.0
MAX_OFFSET_M = 160_000.0
OFFSET_SHARE = 0.18  # of the straight-line trip length


POSITIONS = (0.5, 0.25, 0.75)  # share of the fastest route's length


def via_candidates(origin: LatLon, destination: LatLon, primary: RouteLine) -> list[LatLon]:
    """Via points to try, in order: right and left of the midpoint, then of the quarter points."""
    straight = haversine_m(origin, destination)
    offset = min(MAX_OFFSET_M, max(MIN_OFFSET_M, OFFSET_SHARE * straight))
    bearing = initial_bearing(origin, destination)
    points = []
    for share in POSITIONS:
        anchor, _ = primary.at_distance(primary.distance_m * share)
        points.extend(destination_point(anchor, bearing + side, offset) for side in (90, -90))
    return points


@dataclass(frozen=True)
class Verdict:
    accepted: bool
    reason: str


def judge_variant(candidate: RouteLine, accepted: Sequence[RouteLine], fastest_drive_s: float) -> Verdict:
    if fastest_drive_s > 0 and candidate.drive_s > MAX_DETOUR * fastest_drive_s:
        return Verdict(False, f"detour too long ({candidate.drive_s / fastest_drive_s:.2f}x the fastest)")
    for other in accepted:
        shared = max(
            overlap_fraction(candidate.coords, other.coords),
            overlap_fraction(other.coords, candidate.coords),
        )
        if shared > MAX_OVERLAP:
            return Verdict(False, f"{shared:.0%} shared with an existing route")
    if has_backtrack(candidate.coords):
        return Verdict(False, "doubles back on itself")
    return Verdict(True, "distinct")
