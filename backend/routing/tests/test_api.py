"""End-to-end API tests with the three external services replaced by fakes."""

from datetime import datetime, timedelta, timezone

import pytest
from rest_framework.test import APIClient

from routing.domain.geometry import METERS_PER_MILE, destination_point, haversine_m
from routing.domain.weather import HourlySeries, floor_hour
from routing.providers import open_meteo, osrm, photon

ORIGIN = (35.0, -100.0)
DEST = destination_point(ORIGIN, 90, 120 * METERS_PER_MILE)


def fake_raw_route(points, mph):
    seg_m = [haversine_m(a, b) for a, b in zip(points, points[1:])]
    seg_s = [m / (mph * METERS_PER_MILE / 3600) for m in seg_m]
    return {
        "coords": points,
        "segment_m": seg_m,
        "segment_s": seg_s,
        "duration_s": sum(seg_s),
        "distance_m": sum(seg_m),
        "road_names": "I 40",
    }


def straight(a, b, n=60):
    return [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1)]


def arc(a, b, bulge_deg, n=60):
    """A route that bows north (positive) or south of the straight line."""
    return [
        (a[0] + (b[0] - a[0]) * k / n + bulge_deg * 4 * (k / n) * (1 - k / n), a[1] + (b[1] - a[1]) * k / n)
        for k in range(n + 1)
    ]


@pytest.fixture
def fake_services(monkeypatch):
    """Three routes (straight, north arc, south arc). Wind is 50 mph north of 35.3 N."""
    calls = {"osrm": [], "weather_batches": 0}

    def fetch_routes(waypoints, alternatives=0):
        calls["osrm"].append((tuple(waypoints), alternatives))
        if alternatives:
            return [fake_raw_route(straight(ORIGIN, DEST), 60), fake_raw_route(arc(ORIGIN, DEST, 0.6), 60)]
        return [fake_raw_route(arc(ORIGIN, DEST, -0.6), 58)]

    def fetch_weather(cells, start, end):
        calls["weather_batches"] += 1
        hours = int((end - start).days + 1) * 24
        t0 = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
        out = {}
        for cell in cells:
            windy = cell[0] > 35.3
            out[cell] = HourlySeries(
                start=t0,
                wind_mph=[50.0 if windy else 10.0] * hours,
                gust_mph=[60.0 if windy else 15.0] * hours,
                rain_in=[0.0] * hours,
                snow_in=[0.0] * hours,
                temp_f=[40.0] * hours,
                weather_code=[0] * hours,
            )
        return out

    monkeypatch.setattr(osrm, "fetch_routes", fetch_routes)
    monkeypatch.setattr(open_meteo, "_fetch", fetch_weather)
    return calls


def body(**overrides):
    data = {
        "origin": {"lat": ORIGIN[0], "lon": ORIGIN[1], "label": "Start"},
        "destination": {"lat": DEST[0], "lon": DEST[1], "label": "End"},
        "departure": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        "load_lb": 20_000,
        "interval_mi": 10,
        "hos": True,
    }
    data.update(overrides)
    return data


def test_plan_returns_three_ranked_routes(fake_services):
    resp = APIClient().post("/api/plans", body(), format="json")
    assert resp.status_code == 200, resp.content
    data = resp.json()
    assert [r["id"] for r in data["routes"]] == ["A", "B", "C"]
    assert [r["source"] for r in data["routes"]] == ["osrm", "osrm", "via"]
    assert "OSRM returned 2 routes" in data["notes"][0]

    a, b, c = data["routes"]
    # Route B bows north into 50 mph wind: Severe for a 20,000 lb load.
    assert b["risk"]["miles"]["severe"] > 0
    assert a["risk"]["miles"]["severe"] == 0
    assert data["recommended"] == "A"
    assert data["order"][-1] == "B"
    assert "Route A is recommended" in data["explanation"]

    # Checkpoints every 10 miles, ETAs increasing, miles adding up.
    miles = [cp["mile"] for cp in a["checkpoints"]]
    assert miles[:3] == [0.0, 10.0, 20.0]
    assert miles[-1] == pytest.approx(a["distance_mi"], abs=0.1)
    etas = [datetime.fromisoformat(cp["eta"]) for cp in a["checkpoints"]]
    assert etas == sorted(etas)
    assert sum(cp["miles"] for cp in a["checkpoints"]) == pytest.approx(a["distance_mi"], abs=0.1)
    assert len(a["geometry"]) == len(a["geometry_t"])


def test_heavy_load_turns_severe_wind_into_no_travel(fake_services):
    data = APIClient().post("/api/plans", body(load_lb=35_000), format="json").json()
    b = next(r for r in data["routes"] if r["id"] == "B")
    assert b["risk"]["miles"]["no_travel"] > 0
    assert b["risk"]["max_label"] == "No Travel"
    windy = [cp for cp in b["checkpoints"] if cp["level"] == 4]
    assert windy and all(cp["wind_raised_by_load"] for cp in windy)


def test_heatmap_for_a_plan(fake_services):
    client = APIClient()
    plan = client.post("/api/plans", body(), format="json").json()
    resp = client.get(f"/api/plans/{plan['plan_id']}/heatmap")
    assert resp.status_code == 200
    heat = resp.json()
    n_cells = len(heat["cells"])
    assert heat["hours"] == 49
    assert n_cells > 0
    for key in ("wind_mph", "rain_in_hr", "snow_in_hr", "risk"):
        assert len(heat[key]) == n_cells * 49
    departure = datetime.fromisoformat(plan["request"]["departure"])
    assert datetime.fromisoformat(heat["start"]) == floor_hour(departure)


def test_unknown_plan_heatmap_is_404(fake_services):
    resp = APIClient().get("/api/plans/nope/heatmap")
    assert resp.status_code == 404
    assert "expired" in resp.json()["error"]


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"interval_mi": 15}, "interval mi"),
        ({"load_lb": 90_000}, "load lb"),
        ({"departure": "2020-01-01T00:00:00Z"}, "past"),
        ({"departure": (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()}, "within 7 days"),
    ],
)
def test_plan_validation(fake_services, overrides, message):
    resp = APIClient().post("/api/plans", body(**overrides), format="json")
    assert resp.status_code == 400
    assert message in resp.json()["error"]


def test_same_origin_and_destination_rejected(fake_services):
    resp = APIClient().post("/api/plans", body(destination={"lat": ORIGIN[0], "lon": ORIGIN[1]}), format="json")
    assert resp.status_code == 400
    assert "same place" in resp.json()["error"]


def test_weather_is_cached_between_plans(fake_services):
    client = APIClient()
    client.post("/api/plans", body(), format="json")
    first = fake_services["weather_batches"]
    client.post("/api/plans", body(load_lb=45_000), format="json")
    assert fake_services["weather_batches"] == first


def test_geocode_accepts_coordinates_without_calling_photon(monkeypatch):
    monkeypatch.setattr(photon, "get_json", lambda *a, **k: pytest.fail("should not call Photon"))
    resp = APIClient().get("/api/geocode", {"q": "32.7767, -96.797"})
    assert resp.json()["results"] == [{"label": "32.77670, -96.79700", "lat": 32.7767, "lon": -96.797}]


def test_geocode_maps_photon_features(monkeypatch):
    feature = {
        "geometry": {"coordinates": [-96.79, 32.77]},
        "properties": {"name": "Dallas", "state": "Texas", "countrycode": "US"},
    }
    monkeypatch.setattr(photon, "get_json", lambda *a, **k: {"features": [feature, feature]})
    resp = APIClient().get("/api/geocode", {"q": "dallas"})
    assert resp.json()["results"] == [{"label": "Dallas, Texas, US", "lat": 32.77, "lon": -96.79}]


def test_deep_health_reports_each_service(monkeypatch):
    from routing.api import views

    seen = []

    def fake_probe(url, params=None, **kwargs):
        seen.append(url)
        if "photon" in url:
            return {"ok": False, "error": "ConnectionError: refused", "ms": 3, "addresses": []}
        return {"ok": True, "status": 200, "ms": 40, "addresses": ["192.0.2.1"]}

    monkeypatch.setattr(views, "probe", fake_probe)
    client = APIClient()
    assert client.get("/api/health").json() == {"ok": True}
    data = client.get("/api/health?deep=1").json()
    assert set(data["services"]) == {"routing", "weather", "place_search"}
    assert data["ok"] is False
    assert data["services"]["place_search"]["error"].startswith("ConnectionError")
    assert len(seen) == 3
