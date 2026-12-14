"""Weather risk rules from the assessment brief.

Each checkpoint gets one level per hazard (wind, rain, snow). The checkpoint's
level is the worst of the three. Load weight only changes the wind rule.

Band edges: the brief writes bands like "25-34 mph" and "0.10-0.25 in/hr".
Forecast values are decimals (34.6 mph), so every band includes its lower edge
and excludes the next band's lower edge: [25, 35) is Moderate wind. The top
band follows the brief's own symbol: wind ">= 55" includes 55, while rain
"> 1.00" and snow "> 3.0" exclude the edge (exactly 1.00 in/hr is Severe).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return self.name.replace("_", " ").title()

    @property
    def key(self) -> str:
        return self.name.lower()


@dataclass(frozen=True)
class Bands:
    """Lower edges of the Moderate, High and Severe bands, and the No Travel edge."""

    moderate: float
    high: float
    severe: float
    no_travel: float
    no_travel_inclusive: bool

    def level(self, value: float) -> RiskLevel:
        if value > self.no_travel or (self.no_travel_inclusive and value == self.no_travel):
            return RiskLevel.NO_TRAVEL
        if value >= self.severe:
            return RiskLevel.SEVERE
        if value >= self.high:
            return RiskLevel.HIGH
        if value >= self.moderate:
            return RiskLevel.MODERATE
        return RiskLevel.LOW


WIND_MPH = Bands(moderate=25, high=35, severe=45, no_travel=55, no_travel_inclusive=True)
RAIN_IN_PER_HR = Bands(moderate=0.10, high=0.25, severe=0.50, no_travel=1.00, no_travel_inclusive=False)
SNOW_IN_PER_HR = Bands(moderate=0.5, high=1.0, severe=2.0, no_travel=3.0, no_travel_inclusive=False)

# Load rules (pounds). "More than" in the brief, so the edge itself is not raised.
NO_TRAVEL_WIND_LOAD_LB = 30_000  # 45-54 mph with more than this -> No Travel
SEVERE_WIND_LOAD_LB = 40_000  # 35-44 mph with more than this -> Severe


def wind_level(wind_mph: float, load_lb: float) -> RiskLevel:
    """Wind level after the load rules. 55 mph and above is No Travel for any load."""
    level = WIND_MPH.level(wind_mph)
    if level == RiskLevel.SEVERE and load_lb > NO_TRAVEL_WIND_LOAD_LB:
        return RiskLevel.NO_TRAVEL
    if level == RiskLevel.HIGH and load_lb > SEVERE_WIND_LOAD_LB:
        return RiskLevel.SEVERE
    return level


@dataclass(frozen=True)
class Assessment:
    level: RiskLevel
    wind: RiskLevel
    rain: RiskLevel
    snow: RiskLevel
    wind_raised_by_load: bool
    reason: str


def assess(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lb: float) -> Assessment:
    """Risk for one checkpoint at the moment the truck is expected to pass it."""
    base_wind = WIND_MPH.level(wind_mph)
    wind = wind_level(wind_mph, load_lb)
    rain = RAIN_IN_PER_HR.level(rain_in_hr)
    snow = SNOW_IN_PER_HR.level(snow_in_hr)
    level = max(wind, rain, snow)
    return Assessment(
        level=level,
        wind=wind,
        rain=rain,
        snow=snow,
        wind_raised_by_load=wind > base_wind,
        reason=_reason(level, wind_mph, rain_in_hr, snow_in_hr, wind, rain, snow, wind > base_wind, load_lb),
    )


def _reason(
    level: RiskLevel,
    wind_mph: float,
    rain_in_hr: float,
    snow_in_hr: float,
    wind: RiskLevel,
    rain: RiskLevel,
    snow: RiskLevel,
    raised: bool,
    load_lb: float,
) -> str:
    """One line naming the hazard(s) that set the checkpoint's level."""
    if level == RiskLevel.LOW:
        return "All hazards below Moderate"
    parts = []
    if wind == level:
        text = f"Wind {wind_mph:.1f} mph"
        if raised:
            text += f" with a {load_lb:,.0f} lb load"
        parts.append(text)
    if rain == level:
        parts.append(f"Rain {rain_in_hr:.2f} in/hr")
    if snow == level:
        parts.append(f"Snow {snow_in_hr:.2f} in/hr")
    return " and ".join(parts)
