"""Hourly forecast series and the rule for reading them at a given moment.

Open-Meteo hourly values come in two kinds:
- instantaneous (wind speed, gusts, temperature): the value *at* the top of
  the hour. We interpolate linearly between the two surrounding hours.
- accumulated (rain, showers, snowfall): the total over the *preceding* hour,
  stamped at the end of that hour. A truck passing at 14:20 is inside the
  14:00-15:00 bin, which is stamped 15:00. That total is also the hour's rate
  in inches per hour, which is the unit the risk rules use.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class HourlySeries:
    start: datetime  # UTC time of index 0, on the hour
    wind_mph: list[float]
    gust_mph: list[float]
    rain_in: list[float]  # rain + showers, inches over the preceding hour
    snow_in: list[float]  # snowfall, inches over the preceding hour
    temp_f: list[float]
    weather_code: list[int]

    def __len__(self) -> int:
        return len(self.wind_mph)

    @property
    def end(self) -> datetime:
        return self.start + (len(self) - 1) * HOUR

    def covers(self, when: datetime) -> bool:
        return self.start <= when <= self.end


@dataclass(frozen=True)
class Conditions:
    wind_mph: float
    gust_mph: float
    rain_in_hr: float
    snow_in_hr: float
    temp_f: float
    weather_code: int


class OutsideForecast(ValueError):
    pass


def conditions_at(series: HourlySeries, when: datetime) -> Conditions:
    """Forecast conditions at `when`, rounded to the precision we show.

    Rounding before the risk rules run means the number on screen is exactly
    the number that was classified (34.96 mph shows as 35.0 and is High).
    """
    if when.tzinfo is None:
        raise ValueError("`when` must be timezone-aware")
    if not series.covers(when):
        raise OutsideForecast(f"{when.isoformat()} is outside the forecast window")
    offset_h = (when.astimezone(timezone.utc) - series.start) / HOUR
    lo = int(math.floor(offset_h))
    hi = min(lo + 1, len(series) - 1)
    frac = offset_h - lo
    bin_idx = min(int(math.ceil(offset_h)), len(series) - 1)

    def inst(values: list[float]) -> float:
        return values[lo] + (values[hi] - values[lo]) * frac

    return Conditions(
        wind_mph=round(inst(series.wind_mph), 1),
        gust_mph=round(inst(series.gust_mph), 1),
        rain_in_hr=round(series.rain_in[bin_idx], 2),
        snow_in_hr=round(series.snow_in[bin_idx], 2),
        temp_f=round(inst(series.temp_f), 1),
        weather_code=series.weather_code[bin_idx],
    )


def floor_hour(when: datetime) -> datetime:
    return when.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
