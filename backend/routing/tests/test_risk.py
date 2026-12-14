import pytest

from routing.domain.risk import RiskLevel as L
from routing.domain.risk import RAIN_IN_PER_HR, SNOW_IN_PER_HR, WIND_MPH, assess, wind_level

LIGHT = 10_000  # below every load threshold


@pytest.mark.parametrize(
    "mph, level",
    [(0, L.LOW), (24.9, L.LOW), (25, L.MODERATE), (34.9, L.MODERATE), (35, L.HIGH), (44.9, L.HIGH),
     (45, L.SEVERE), (54.9, L.SEVERE), (55, L.NO_TRAVEL), (80, L.NO_TRAVEL)],
)
def test_wind_bands(mph, level):
    assert WIND_MPH.level(mph) == level


@pytest.mark.parametrize(
    "inches, level",
    [(0, L.LOW), (0.09, L.LOW), (0.10, L.MODERATE), (0.24, L.MODERATE), (0.25, L.HIGH), (0.49, L.HIGH),
     (0.50, L.SEVERE), (1.00, L.SEVERE), (1.01, L.NO_TRAVEL)],
)
def test_rain_bands(inches, level):
    assert RAIN_IN_PER_HR.level(inches) == level


@pytest.mark.parametrize(
    "inches, level",
    [(0, L.LOW), (0.49, L.LOW), (0.5, L.MODERATE), (0.99, L.MODERATE), (1.0, L.HIGH), (1.99, L.HIGH),
     (2.0, L.SEVERE), (3.0, L.SEVERE), (3.01, L.NO_TRAVEL)],
)
def test_snow_bands(inches, level):
    assert SNOW_IN_PER_HR.level(inches) == level


@pytest.mark.parametrize("load", [0, 30_000, 45_000, 80_000])
def test_55_mph_is_no_travel_for_any_load(load):
    assert wind_level(55, load) == L.NO_TRAVEL


@pytest.mark.parametrize(
    "mph, load, level",
    [
        (45, 30_000, L.SEVERE),  # "more than 30,000": the edge itself is not raised
        (45, 30_001, L.NO_TRAVEL),
        (54.9, 35_000, L.NO_TRAVEL),
        (35, 40_000, L.HIGH),
        (35, 40_001, L.SEVERE),
        (44.9, 60_000, L.SEVERE),
        (34.9, 80_000, L.MODERATE),  # below 35 mph the load doesn't matter
        (25, 80_000, L.MODERATE),
    ],
)
def test_load_rules(mph, load, level):
    assert wind_level(mph, load) == level


def test_checkpoint_takes_the_worst_hazard():
    a = assess(wind_mph=20, rain_in_hr=0.3, snow_in_hr=1.5, load_lb=LIGHT)
    assert (a.wind, a.rain, a.snow) == (L.LOW, L.HIGH, L.HIGH)
    assert a.level == L.HIGH
    assert a.reason == "Rain 0.30 in/hr and Snow 1.50 in/hr"


def test_reason_mentions_the_load_when_it_raised_the_level():
    a = assess(wind_mph=38, rain_in_hr=0, snow_in_hr=0, load_lb=42_000)
    assert a.level == L.SEVERE
    assert a.wind_raised_by_load
    assert a.reason == "Wind 38.0 mph with a 42,000 lb load"


def test_calm_checkpoint():
    a = assess(5, 0, 0, LIGHT)
    assert a.level == L.LOW
    assert not a.wind_raised_by_load
    assert a.reason == "All hazards below Moderate"


def test_labels():
    assert L.NO_TRAVEL.label == "No Travel"
    assert L.NO_TRAVEL.key == "no_travel"
