"""Hour-by-hour weather over the trip corridor for the 0-48 h slider.

Fetched separately from the plan so routes appear on the map first and the
heatmap fills in a moment later.
"""

from __future__ import annotations

from datetime import timedelta

from django.core.cache import cache

from ..domain.heatmap import corridor_grid
from ..domain.risk import assess
from ..domain.weather import conditions_at, floor_hour
from ..providers import open_meteo
from .planner import HEATMAP_HOURS, PlanError


def plan_heatmap(plan_id: str) -> dict:
    ctx = cache.get(f"plan:{plan_id}")
    if ctx is None:
        raise PlanError("This plan has expired. Plan the trip again.", status=404)
    grid = corridor_grid(ctx["routes"])
    start = floor_hour(ctx["departure"])
    hours = [start + timedelta(hours=h) for h in range(HEATMAP_HOURS + 1)]
    start_day, end_day = ctx["window"]
    series = open_meteo.hourly_series((centre for _, centre in grid.cells), start_day, end_day)

    # Flat arrays, cell-major: value for cell k at hour h is at k * len(hours) + h.
    wind, rain, snow, risk = [], [], [], []
    for _, centre in grid.cells:
        s = series[open_meteo.snap(centre)]
        for t in hours:
            c = conditions_at(s, t)
            wind.append(c.wind_mph)
            rain.append(c.rain_in_hr)
            snow.append(c.snow_in_hr)
            risk.append(int(assess(c.wind_mph, c.rain_in_hr, c.snow_in_hr, ctx["load_lb"]).level))
    return {
        "plan_id": plan_id,
        "start": start.isoformat(),
        "hours": len(hours),
        "grid": {"cols": grid.cols, "rows": grid.rows, "corners": grid.corners},
        "cells": [idx for idx, _ in grid.cells],
        "wind_mph": wind,
        "rain_in_hr": rain,
        "snow_in_hr": snow,
        "risk": risk,
    }
