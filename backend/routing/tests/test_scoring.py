import pytest

from routing.domain.risk import RiskLevel as L
from routing.domain.scoring import Candidate, attribute_miles, recommend, route_risk

HOUR = 3600


def test_miles_split_halfway_between_checkpoints():
    assert attribute_miles([0, 10, 20, 25], 25) == [5, 10, 7.5, 2.5]


def test_miles_always_add_up_to_route_length():
    positions = [0, 50, 100, 150, 163.4]
    assert sum(attribute_miles(positions, 163.4)) == pytest.approx(163.4)


def test_single_checkpoint_covers_whole_route():
    assert attribute_miles([0], 0.4) == [0.4]


def test_route_risk_totals_and_weighted_average():
    risk = route_risk([L.LOW, L.HIGH, L.SEVERE, L.LOW], [5, 10, 10, 5])
    assert risk.miles[L.HIGH] == 10
    assert risk.severe_miles == 10
    assert risk.average == pytest.approx((0 * 5 + 2 * 10 + 3 * 10 + 0 * 5) / 30)
    assert risk.max_level == L.SEVERE


def _route(rid, levels_miles, hours):
    levels = [lv for lv, _ in levels_miles]
    miles = [mi for _, mi in levels_miles]
    return Candidate(rid, route_risk(levels, miles), hours * HOUR)


def test_fewest_severe_miles_beats_everything_else():
    a = _route("A", [(L.SEVERE, 10), (L.LOW, 90)], 10)
    b = _route("B", [(L.HIGH, 80), (L.LOW, 20)], 14)  # more High, slower, but no Severe
    rec = recommend([a, b])
    assert rec.best == "B"
    assert rec.explanation == "Route B is recommended. Against Route A, the fewest Severe miles decides: 0.0 mi vs 10.0 mi (A)."


def test_then_fewest_high_miles():
    a = _route("A", [(L.HIGH, 30), (L.LOW, 70)], 10)
    b = _route("B", [(L.HIGH, 20), (L.MODERATE, 80)], 12)
    rec = recommend([a, b])
    assert rec.best == "B"
    assert "Route A ties with it on Severe miles, so the fewest High miles decides: 20.0 mi vs 30.0 mi (A)." in rec.explanation


def test_then_lowest_average_risk():
    a = _route("A", [(L.MODERATE, 50), (L.LOW, 50)], 10)
    b = _route("B", [(L.MODERATE, 20), (L.LOW, 80)], 11)
    assert recommend([a, b]).best == "B"


def test_then_shortest_travel_time():
    a = _route("A", [(L.LOW, 100)], 12)
    b = _route("B", [(L.LOW, 100)], 10)
    c = _route("C", [(L.LOW, 100)], 11)
    rec = recommend([a, b, c])
    assert rec.order == ["B", "C", "A"]
    assert rec.explanation == (
        "Route B is recommended. Routes C and A tie with it on Severe miles and High miles, "
        "and their average risk is within 0.25 of the lowest, "
        "so the shortest travel time decides: 10h 00m vs 11h 00m (C) and 12h 00m (A)."
    )


def test_similar_average_risk_lets_travel_time_decide():
    # A has a few Moderate miles (avg 0.11) but is far faster than the calm detour B.
    a = _route("A", [(L.MODERATE, 50), (L.LOW, 389)], 7.4)
    b = _route("B", [(L.LOW, 640)], 20.2)
    rec = recommend([a, b])
    assert rec.best == "A"
    assert "average risk is within 0.25 of the lowest" in rec.explanation


def test_tolerance_zero_is_strictly_lexicographic():
    a = _route("A", [(L.MODERATE, 50), (L.LOW, 389)], 7.4)
    b = _route("B", [(L.LOW, 640)], 20.2)
    rec = recommend([a, b], tolerance=0)
    assert rec.best == "B"
    assert "the lowest average risk decides: 0.00 vs 0.11 (A)" in rec.explanation


def test_clearly_lower_average_risk_still_wins_over_time():
    a = _route("A", [(L.MODERATE, 60), (L.LOW, 40)], 10)  # avg 0.60
    b = _route("B", [(L.MODERATE, 20), (L.LOW, 80)], 12)  # avg 0.20
    rec = recommend([a, b])
    assert rec.best == "B"
    assert "the lowest average risk decides: 0.20 vs 0.60 (A)" in rec.explanation


def test_order_ranks_every_route():
    a = _route("A", [(L.SEVERE, 5), (L.LOW, 95)], 9)
    b = _route("B", [(L.HIGH, 5), (L.LOW, 95)], 11)
    c = _route("C", [(L.LOW, 100)], 12)
    assert recommend([a, b, c]).order == ["C", "B", "A"]


def test_no_travel_miles_rank_worse_than_severe_miles():
    a = _route("A", [(L.NO_TRAVEL, 5), (L.LOW, 95)], 10)
    b = _route("B", [(L.SEVERE, 40), (L.LOW, 60)], 10)
    assert recommend([a, b]).best == "B"


def test_differences_below_display_precision_are_ties():
    a = _route("A", [(L.SEVERE, 10.02), (L.LOW, 90)], 9)
    b = _route("B", [(L.SEVERE, 10.0), (L.LOW, 90)], 10)
    # 10.02 and 10.0 both show as 10.0 Severe miles, so time decides.
    assert recommend([a, b]).best == "A"


def test_only_one_route():
    rec = recommend([_route("A", [(L.LOW, 10)], 1)])
    assert rec.best == "A"
    assert rec.order == ["A"]
