"""Turn checkpoint risk into route totals, and pick the recommended route.

Miles: each checkpoint stands for the stretch of road that is closer to it
than to its neighbours (half-way to the previous checkpoint, half-way to the
next). The stretches add up to the route's full length, so "Severe miles"
means "miles of road whose nearest checkpoint is Severe".

Ranking (from the brief, in order):
  1. fewest Severe miles
  2. fewest High miles
  3. lowest average risk
  4. shortest travel time

Two interpretations, both deliberate:
- No Travel is stricter than Severe, so No Travel miles are compared before
  step 1: a route through No Travel conditions never beats one without.
- Average risk is a decimal (0 = all Low ... 4 = all No Travel), so two
  routes almost never tie on it exactly, and compared strictly, step 4 would
  never decide anything. That contradicts the brief's "balancing weather
  risk and travel time" and leads to picks like a 20-hour detour to avoid
  a few Moderate-wind miles on a 7-hour trip. So routes whose average is
  within AVERAGE_RISK_TOLERANCE (a quarter of a level) of the lowest count
  as equally safe, and the fastest of them wins. Severe and High miles stay
  strict. Set the tolerance to 0 for a strictly lexicographic order.

Miles are compared at 0.1 mile and average risk at 0.01, the precision the
UI shows, so the result never hinges on a difference the driver can't see.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .risk import RiskLevel


def attribute_miles(positions_mi: Sequence[float], total_mi: float) -> list[float]:
    """Miles of road each checkpoint stands for (nearest-checkpoint rule).

    `positions_mi` are checkpoint positions along the route, ascending, with the
    first at 0 and the last at the destination.
    """
    n = len(positions_mi)
    if n == 0:
        return []
    if n == 1:
        return [total_mi]
    bounds = [0.0]
    for a, b in zip(positions_mi, positions_mi[1:]):
        bounds.append((a + b) / 2)
    bounds.append(total_mi)
    return [max(0.0, hi - lo) for lo, hi in zip(bounds, bounds[1:])]


@dataclass(frozen=True)
class RouteRisk:
    miles: dict[RiskLevel, float]
    average: float
    max_level: RiskLevel

    @property
    def severe_miles(self) -> float:
        return self.miles[RiskLevel.SEVERE]

    @property
    def high_miles(self) -> float:
        return self.miles[RiskLevel.HIGH]

    @property
    def no_travel_miles(self) -> float:
        return self.miles[RiskLevel.NO_TRAVEL]


def route_risk(levels: Sequence[RiskLevel], miles: Sequence[float]) -> RouteRisk:
    """Miles per level, mile-weighted average level (0 = Low ... 4 = No Travel), worst level."""
    if len(levels) != len(miles):
        raise ValueError("levels and miles must have the same length")
    totals = {level: 0.0 for level in RiskLevel}
    for level, mi in zip(levels, miles):
        totals[level] += mi
    total = sum(miles)
    average = sum(int(level) * mi for level, mi in zip(levels, miles)) / total if total else 0.0
    return RouteRisk(miles=totals, average=average, max_level=max(levels, default=RiskLevel.LOW))


@dataclass(frozen=True)
class Candidate:
    """What the ranking needs to know about one route."""

    route_id: str
    risk: RouteRisk
    travel_s: float


AVERAGE_RISK_TOLERANCE = 0.25


def _miles_key(c: Candidate) -> tuple[float, float, float]:
    return (round(c.risk.no_travel_miles, 1), round(c.risk.severe_miles, 1), round(c.risk.high_miles, 1))


def _avg(c: Candidate) -> float:
    return round(c.risk.average, 2)


def _pick(pool: Sequence[Candidate], tolerance: float) -> Candidate:
    """Best route of a pool: steps 1-2 strictly, step 3 with tolerance, then step 4."""
    least = min(_miles_key(c) for c in pool)
    safest = [c for c in pool if _miles_key(c) == least]
    lowest = min(_avg(c) for c in safest)
    similar = [c for c in safest if _avg(c) <= lowest + tolerance + 1e-9]
    return min(similar, key=lambda c: (round(c.travel_s), _avg(c)))


@dataclass(frozen=True)
class Recommendation:
    order: list[str]  # route ids, best first
    best: str
    explanation: str


_CRITERIA = (
    ("No Travel miles", "the fewest No Travel miles"),
    ("Severe miles", "the fewest Severe miles"),
    ("High miles", "the fewest High miles"),
    ("average risk", "the lowest average risk"),
    ("travel time", "the shortest travel time"),
)


def recommend(candidates: Sequence[Candidate], tolerance: float = AVERAGE_RISK_TOLERANCE) -> Recommendation:
    if not candidates:
        raise ValueError("no routes to rank")
    remaining = list(candidates)
    ranked: list[Candidate] = []
    while remaining:
        best = _pick(remaining, tolerance)
        ranked.append(best)
        remaining.remove(best)
    best = ranked[0]
    order = [c.route_id for c in ranked]
    if len(ranked) == 1:
        return Recommendation(order, best.route_id, f"Route {best.route_id} is the only route found.")
    return Recommendation(order, best.route_id, _explain(best, ranked[1:], candidates, tolerance))


def _deciding_step(best: Candidate, other: Candidate, lowest_avg: float, tolerance: float) -> int | None:
    """Index into _CRITERIA of the step that put `best` ahead of `other`."""
    for i, (a, b) in enumerate(zip(_miles_key(best), _miles_key(other))):
        if a != b:
            return i
    if _avg(other) > lowest_avg + tolerance + 1e-9:
        return 3
    if round(best.travel_s) != round(other.travel_s):
        return 4
    if _avg(best) != _avg(other):
        return 3
    return None


def _explain(best: Candidate, others: Sequence[Candidate], everyone: Sequence[Candidate], tolerance: float) -> str:
    """Say which step separates the best route from the others.

    e.g. "Route A is recommended. Routes B and C tie with it on Severe miles
    and High miles, and their average risk is within 0.25 of the lowest,
    so the shortest travel time decides: 7h 23m vs 20h 10m (B) and 21h 40m (C)."
    """
    lowest_avg = min(_avg(c) for c in everyone if _miles_key(c) == _miles_key(best))
    groups: dict[int | None, list[Candidate]] = {}
    for other in others:
        groups.setdefault(_deciding_step(best, other, lowest_avg, tolerance), []).append(other)

    parts = [f"Route {best.route_id} is recommended."]
    for step, group in groups.items():
        ids = [c.route_id for c in group]
        names = f"Route {ids[0]}" if len(ids) == 1 else f"Routes {_join(ids)}"
        verb = "ties" if len(ids) == 1 else "tie"
        if step is None:
            parts.append(f"{names} {verb} with it on every step.")
            continue
        theirs = _join([f"{_fmt(step, _value(c, step))} ({c.route_id})" for c in group])
        decided = f"{_CRITERIA[step][1]} decides: {_fmt(step, _value(best, step))} vs {theirs}"
        # Leave "No Travel miles" out of the tie list when nobody has any.
        tied = [_CRITERIA[i][0] for i in range(min(step, 3)) if i > 0 or _miles_key(best)[0] > 0]
        if step == 4 and tolerance > 0:
            pronoun = "its" if len(ids) == 1 else "their"
            similar = f"{pronoun} average risk is within {tolerance:.2f} of the lowest"
            lead = f"{names} {verb} with it on {_join(tied)}, and {similar}" if tied else f"For {names}, {similar}"
            parts.append(f"{lead}, so {decided}.")
        elif tied:
            parts.append(f"{names} {verb} with it on {_join(tied)}, so {decided}.")
        else:
            parts.append(f"Against {names}, {decided}.")
    return " ".join(parts)


def _value(c: Candidate, step: int) -> float:
    if step <= 2:
        return _miles_key(c)[step]
    if step == 3:
        return _avg(c)
    return c.travel_s


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _fmt(idx: int, value: float) -> str:
    if idx <= 2:
        return f"{value:,.1f} mi"
    if idx == 3:
        return f"{value:.2f}"
    hours, minutes = divmod(round(value / 60), 60)
    return f"{hours}h {minutes:02d}m"
