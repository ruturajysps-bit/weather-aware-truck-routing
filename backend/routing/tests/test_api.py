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
    sent = {}

    def fake_get_json(url, params=None, **kwargs):
        sent.update(params)
        return {"features": [feature, feature]}

    monkeypatch.setattr(photon, "get_json", fake_get_json)
    resp = APIClient().get("/api/geocode", {"q": "dallas"})
    assert resp.json()["results"] == [{"label": "Dallas, Texas, US", "lat": 32.77, "lon": -96.79}]
    # Continental US only, and no rivers or parks ("North Platte" must find the city).
    assert sent["bbox"] == "-125,24,-66,50"
    assert "city" in sent["layer"] and "other" not in sent["layer"]
    assert "lat" not in sent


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


def as_open_meteo(series):
    """An HourlySeries in the shape Open-Meteo returns (what the browser posts back)."""
    times = [(series.start + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(len(series))]
    return {
        "hourly": {
            "time": times,
            "wind_speed_10m": series.wind_mph,
            "wind_gusts_10m": series.gust_mph,
            "rain": series.rain_in,
            "showers": [0.0] * len(series),
            "snowfall": series.snow_in,
            "temperature_2m": series.temp_f,
            "weather_code": series.weather_code,
        }
    }


@pytest.fixture
def rate_limited(fake_services, monkeypatch):
    """Open-Meteo answers this server with 429; the 'browser' can still fetch with the fake."""
    from routing.providers.http import RateLimited

    browser_fetch = open_meteo._fetch

    def limited(cells, start, end):
        raise RateLimited("rate-limited", status=503)

    monkeypatch.setattr(open_meteo, "_fetch", limited)
    return browser_fetch


def relay(client, resp, browser_fetch, tamper=None):
    """Do what the browser does: fetch every batch, post the results back."""
    from datetime import date

    info = resp.json()["weather_relay"]
    items = []
    for params in info["batches"]:
        cells = list(zip(map(float, params["latitude"].split(",")), map(float, params["longitude"].split(","))))
        start, end = date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])
        fetched = browser_fetch(cells, start, end)
        items += [as_open_meteo(fetched[c]) for c in cells]
    if tamper:
        tamper(items)
    return client.post("/api/weather-relay", {"token": info["token"], "results": items}, format="json")


def test_rate_limited_plan_is_completed_through_the_browser_relay(rate_limited):
    client = APIClient()
    first = client.post("/api/plans", body(), format="json")
    assert first.status_code == 503
    info = first.json()["weather_relay"]
    assert info["url"] == "https://api.open-meteo.com/v1/forecast"
    assert "apikey" not in info["batches"][0]
    assert all(len(b["latitude"].split(",")) <= open_meteo.BATCH for b in info["batches"])

    stored = relay(client, first, rate_limited)
    assert stored.status_code == 200 and stored.json()["stored"] > 0
    second = client.post("/api/plans", body(), format="json")
    assert second.status_code == 200, second.content
    assert second.json()["recommended"] == "A"

    heat = client.get(f"/api/plans/{second.json()['plan_id']}/heatmap")
    assert heat.status_code == 503
    assert relay(client, heat, rate_limited).status_code == 200
    assert client.get(f"/api/plans/{second.json()['plan_id']}/heatmap").status_code == 200


def test_relay_token_works_once(rate_limited):
    client = APIClient()
    first = client.post("/api/plans", body(), format="json")
    assert relay(client, first, rate_limited).status_code == 200
    again = relay(client, first, rate_limited)
    assert again.status_code == 404


def test_relay_rejects_impossible_values_and_wrong_counts(rate_limited):
    client = APIClient()
    first = client.post("/api/plans", body(), format="json")

    def windy(items):
        items[0]["hourly"]["wind_speed_10m"][5] = 900.0

    assert relay(client, first, rate_limited, tamper=windy).status_code == 400
    assert relay(client, first, rate_limited, tamper=lambda items: items.pop()).status_code == 400
    bad = client.post("/api/weather-relay", {"token": "x" * 5, "results": []}, format="json")
    assert bad.status_code == 400
