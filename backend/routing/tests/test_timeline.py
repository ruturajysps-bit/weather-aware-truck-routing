import pytest

from routing.domain.geometry import METERS_PER_MILE
from routing.domain.timeline import HosRules, elapsed_at, plan_stops, truck_durations

H = 3600.0


def test_speed_cap_slows_fast_segments_only():
    # 1 mile at 75 mph (48 s) is slowed to 65 mph; 1 mile at 30 mph (120 s) is unchanged.
    out = truck_durations([METERS_PER_MILE, METERS_PER_MILE], [48.0, 120.0], max_speed_mph=65)
    assert out[0] == pytest.approx(3600 / 65)
    assert out[1] == 120.0


def test_short_trip_needs_no_stops():
    assert plan_stops(7.9 * H) == []
    assert plan_stops(8 * H) == []  # arriving exactly at 8 h needs no break


def test_break_after_8_hours():
    stops = plan_stops(10 * H)
    assert [(s.kind, s.drive_s / H, s.duration_s / H) for s in stops] == [("break", 8, 0.5)]


def test_two_day_trip_schedule():
    stops = plan_stops(25 * H)
    assert [(s.kind, s.drive_s / H) for s in stops] == [
        ("break", 8), ("rest", 11), ("break", 19), ("rest", 22),
    ]


def test_elapsed_time_adds_completed_stops():
    stops = plan_stops(25 * H)
    assert elapsed_at(5 * H, stops) == 5 * H
    assert elapsed_at(8 * H, stops) == 8 * H  # reached just as the break starts
    assert elapsed_at(9 * H, stops) == 9.5 * H
    assert elapsed_at(12 * H, stops) == 12 * H + 0.5 * H + 10 * H
    assert elapsed_at(25 * H, stops) == 25 * H + 2 * 0.5 * H + 2 * 10 * H


def test_hos_off():
    assert plan_stops(30 * H, None) == []


def test_custom_rules():
    rules = HosRules(break_after_s=2 * H, break_s=0.25 * H, shift_drive_s=3 * H, rest_s=1 * H)
    assert [(s.kind, s.drive_s / H) for s in plan_stops(7 * H, rules)] == [
        ("break", 2), ("rest", 3), ("break", 5), ("rest", 6),
    ]
