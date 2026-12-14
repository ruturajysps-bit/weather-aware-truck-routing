from datetime import datetime, timedelta, timezone

import pytest

from routing.domain.weather import HourlySeries, OutsideForecast, conditions_at, floor_hour
from routing.providers.open_meteo import parse_series, snap

T0 = datetime(2026, 12, 15, 0, 0, tzinfo=timezone.utc)


def series(**overrides) -> HourlySeries:
    n = 4
    base = dict(
        start=T0,
        wind_mph=[10.0, 20.0, 40.0, 40.0],
        gust_mph=[15.0, 25.0, 50.0, 50.0],
        rain_in=[0.0, 0.05, 0.30, 0.0],  # totals over the hour *ending* at each stamp
        snow_in=[0.0] * n,
        temp_f=[30.0, 32.0, 34.0, 36.0],
        weather_code=[0, 61, 63, 0],
    )
    base.update(overrides)
    return HourlySeries(**base)


def test_wind_is_interpolated_between_hours():
    c = conditions_at(series(), T0 + timedelta(minutes=30))
    assert c.wind_mph == 15.0
    assert c.temp_f == 31.0


def test_precipitation_uses_the_hour_bin_that_contains_the_eta():
    # 01:20 is inside 01:00-02:00, whose total is stamped 02:00.
    c = conditions_at(series(), T0 + timedelta(hours=1, minutes=20))
    assert c.rain_in_hr == 0.30
    assert c.weather_code == 63


def test_exactly_on_the_hour_reads_that_stamp():
    c = conditions_at(series(), T0 + timedelta(hours=1))
    assert c.wind_mph == 20.0
    assert c.rain_in_hr == 0.05


def test_values_are_rounded_before_classification():
    c = conditions_at(series(wind_mph=[34.96, 34.96, 34.96, 34.96]), T0)
    assert c.wind_mph == 35.0


def test_outside_window_raises():
    with pytest.raises(OutsideForecast):
        conditions_at(series(), T0 + timedelta(hours=3, minutes=1))
    with pytest.raises(OutsideForecast):
        conditions_at(series(), T0 - timedelta(minutes=1))


def test_naive_datetime_rejected():
    with pytest.raises(ValueError):
        conditions_at(series(), datetime(2026, 12, 15))


def test_floor_hour_converts_to_utc():
    est = timezone(timedelta(hours=-5))
    assert floor_hour(datetime(2026, 12, 15, 9, 45, tzinfo=est)) == datetime(2026, 12, 15, 14, 0, tzinfo=timezone.utc)


def test_parse_open_meteo_hourly_block():
    hourly = {
        "time": ["2026-12-15T00:00", "2026-12-15T01:00"],
        "wind_speed_10m": [12.3, None],
        "wind_gusts_10m": [20.0, 22.0],
        "rain": [0.01, 0.02],
        "showers": [0.10, None],
        "snowfall": [0.0, 0.6],
        "temperature_2m": [31.0, 30.0],
        "weather_code": [61, 71],
    }
    s = parse_series(hourly)
    assert s.start == T0
    assert s.wind_mph == [12.3, 0.0]  # gaps become 0
    assert s.rain_in == pytest.approx([0.11, 0.02])  # rain + showers
    assert s.snow_in == [0.0, 0.6]
    assert s.weather_code == [61, 71]


def test_snap_to_tenth_degree():
    assert snap((32.7767, -96.797)) == (32.8, -96.8)
    assert snap((32.74, -96.84)) == (32.7, -96.8)


def test_http_session_never_waits_out_retry_after():
    """A 429 with Retry-After must come straight back so the browser relay can take over."""
    from routing.providers.http import session

    retry = session().adapters["https://"].max_retries
    assert retry.respect_retry_after_header is False
    assert retry.read == 0
