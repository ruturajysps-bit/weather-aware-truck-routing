import pytest

from routing.domain.alternatives import judge_variant, via_candidates
from routing.domain.geometry import (
    METERS_PER_MILE,
    destination_point,
    has_backtrack,
    haversine_m,
    overlap_fraction,
    simplify,
)
from routing.domain.heatmap import corridor_grid
from routing.domain.route import build_route_line, sample_checkpoints


def straight_line(start=(35.0, -100.0), bearing=90.0, miles=100.0, step_mi=0.5):
    n = int(miles / step_mi)
    return [destination_point(start, bearing, k * step_mi * METERS_PER_MILE) for k in range(n + 1)]


def line_from(coords, mph=60.0, max_speed=65.0):
    seg_m = [haversine_m(a, b) for a, b in zip(coords, coords[1:])]
    seg_s = [m / (mph * METERS_PER_MILE / 3600) for m in seg_m]
    return build_route_line(coords, seg_m, seg_s, sum(seg_s), max_speed)


def test_haversine_known_distance():
    # Dallas to Denver is about 663 miles as the crow flies.
    assert haversine_m((32.7767, -96.797), (39.7392, -104.9903)) / METERS_PER_MILE == pytest.approx(663, abs=3)


def test_checkpoints_every_interval_plus_destination():
    line = line_from(straight_line(miles=100))
    samples = sample_checkpoints(line, 25)
    miles = [round(s.distance_m / METERS_PER_MILE, 3) for s in samples]
    assert miles == [0, 25, 50, 75, 100]


def test_checkpoint_close_to_destination_is_merged():
    line = line_from(straight_line(miles=50.5))
    miles = [round(s.distance_m / METERS_PER_MILE, 1) for s in sample_checkpoints(line, 10)]
    assert miles == [0, 10, 20, 30, 40, 50.5]


def test_checkpoint_drive_time_follows_speed():
    line = line_from(straight_line(miles=120), mph=60)
    samples = sample_checkpoints(line, 50)
    assert samples[1].drive_s == pytest.approx(50 * 60, rel=1e-3)  # 50 miles at 60 mph


def test_speed_cap_applies_when_building_a_route():
    line = line_from(straight_line(miles=65), mph=80, max_speed=65)
    assert line.drive_s == pytest.approx(3600, rel=1e-3)  # 65 miles at the 65 mph cap


def test_engine_total_includes_turn_penalties():
    coords = straight_line(miles=10, step_mi=5)
    seg_m = [haversine_m(a, b) for a, b in zip(coords, coords[1:])]
    line = build_route_line(coords, seg_m, [100.0, 100.0], total_car_s=300.0, max_speed_mph=1000)
    assert line.drive_s == pytest.approx(300.0)


def test_simplify_keeps_ends_and_drops_collinear_points():
    pts = straight_line(miles=10, step_mi=0.1)
    assert simplify(pts, 30) == [0, len(pts) - 1]


def test_overlap_of_same_and_parallel_routes():
    a = straight_line(miles=60)
    far = straight_line(start=destination_point((35.0, -100.0), 0, 20_000), miles=60)
    assert overlap_fraction(a, a) == pytest.approx(1.0)
    assert overlap_fraction(a, far) == 0.0


def test_backtrack_detected():
    out = straight_line(miles=10)
    spur = out + list(reversed(out))[1:]
    assert not has_backtrack(out)
    assert has_backtrack(spur)


def test_via_candidates_sit_either_side_of_the_route():
    coords = straight_line(miles=200, bearing=90)
    line = line_from(coords)
    cands = via_candidates(coords[0], coords[-1], line)
    assert len(cands) == 6
    mid = line.at_distance(line.distance_m / 2)[0]
    right, left = cands[0], cands[1]
    assert (right[0] - mid[0]) * (left[0] - mid[0]) < 0  # one on each side of the midpoint
    quarter = line.at_distance(line.distance_m / 4)[0]
    assert abs(cands[2][1] - quarter[1]) < 0.05  # next pair sits beside the quarter point
    assert haversine_m(mid, right) == pytest.approx(haversine_m(quarter, cands[2]), rel=0.01)


def test_variant_rules():
    base = line_from(straight_line(miles=100))
    same = line_from(straight_line(miles=100))
    assert not judge_variant(same, [base], base.drive_s).accepted

    slow = line_from(straight_line(start=(36.0, -100.0), miles=100), mph=35)
    verdict = judge_variant(slow, [base], base.drive_s)
    assert not verdict.accepted and "detour" in verdict.reason

    other = line_from(straight_line(start=(36.0, -100.0), miles=100))
    assert judge_variant(other, [base], base.drive_s).accepted


def test_corridor_grid_covers_route_and_skips_far_cells():
    route = straight_line(miles=300)
    grid = corridor_grid([route], buffer_m=40_000)
    assert 1 <= grid.cols <= 32 and 1 <= grid.rows <= 32
    assert grid.cells, "corridor should not be empty"
    assert len(grid.cells) < grid.cols * grid.rows  # far corners are skipped
    for _, centre in grid.cells:
        nearest = min(haversine_m(centre, p) for p in route)
        assert nearest < 80_000
    # Every point of the route has a corridor cell close by.
    for p in route[::20]:
        assert min(haversine_m(p, c) for _, c in grid.cells) < 40_000
    tl, tr, br, bl = grid.corners
    assert tl[1] == tr[1] > br[1] == bl[1]
    assert tl[0] == bl[0] < tr[0] == br[0]
