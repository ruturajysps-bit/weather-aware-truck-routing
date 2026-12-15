# Weather-Aware Truck Routing

A React + Django app that helps a truck driver pick the safest route. Enter an
origin, a destination, a departure time and the load weight. The app builds
three route options, samples the forecast at checkpoints along each one *for
the moment the truck will get there*, scores the weather risk with the rules in
the brief, and recommends a route. The map shows every route, checkpoint, risk
level, ETA and rest stop, plus a weather heatmap over the trip corridor with a
0–48 hour forecast slider.

**Live app:** https://weather-aware-truck-routing-jw81.onrender.com (Render free plan: the first
visit after 15 idle minutes takes about a minute while it wakes up) · **Walkthrough video (about 6 min):**
https://weather-aware-truck-routing-jw81.onrender.com/walkthrough/ (built with Claude Code, which also
recorded the video, so the narration is computer-generated)

## Quick start

Needs Python 3.12+ and Node 22.12+. No API keys: every service used is free and
keyless.

```bash
# API (http://127.0.0.1:8000)
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
cd backend && ../.venv/bin/python manage.py runserver
```

```bash
# UI with hot reload (http://localhost:5173, proxies /api to :8000)
cd frontend && npm ci && npm run dev
```

Or run it the way it is hosted, as one container on port 8000:

```bash
docker build -t truck-routing .
docker run -p 8000:8000 -e DJANGO_SECRET_KEY=dev -e DJANGO_SSL_REDIRECT=0 truck-routing
```

Tests:

```bash
cd backend && ../.venv/bin/pytest -q        # risk rules, ranking, timing, geometry, API
cd frontend && npm test && npm run lint     # truck position, colours, heatmap painting
```

## How it works

```
 browser                         Django API                          free services
 ───────                         ──────────                          ─────────────
 place search  ── GET /api/geocode ──▶ photon.py ─────────────────▶ Photon (OSM)
 "Find route"  ── POST /api/plans ──▶ planner.py
                                      ├ osrm.py: 3 routes ────────▶ OSRM
                                      ├ route.py / timeline.py: checkpoints + truck ETAs
                                      ├ open_meteo.py: hourly forecast ─▶ Open-Meteo
                                      ├ weather.py: conditions at each ETA
                                      ├ risk.py: level per checkpoint
                                      └ scoring.py: miles per level, ranking, explanation
 map fills in  ── GET /api/plans/<id>/heatmap ──▶ heatmap.py (corridor grid × 49 hours)
```

The rules live in `backend/routing/domain/`: plain Python with no Django or
network code, so every rule is unit-tested on its own. `services/` wires the
rules to the APIs, `providers/` talks to the APIs, and `api/` is a thin DRF
layer that validates input.

### 1. Three routes

OSRM's public server is asked for alternatives first. It often finds only one
or two on long trips, so the app adds **via-point variants**: it routes through
a point placed to the side of the fastest route (beside its midpoint, then
beside the quarter points) and keeps a variant only if it

- shares at most 80% of its length with a route already chosen (checked both
  ways, so "the same route plus a side trip" is rejected),
- takes at most 1.5× the fastest route's driving time, and
- never doubles back on itself (a via point on a side road makes the engine
  drive up it and back).

If no variant passes, fewer than three routes are shown and the UI says why.
Variants are labelled "via point" in the route cards.
See `domain/alternatives.py`.

### 2. Checkpoints and truck ETAs

Checkpoints sit at mile 0, every 10, 25 or 50 miles (user's choice) and at the
destination. Each one gets an ETA from the route's per-segment travel times,
corrected twice for a truck (`domain/timeline.py`):

- **Speed cap.** OSRM only has a car profile on its public server. No segment
  is driven faster than 65 mph (`TRUCK_MAX_SPEED_MPH`).
- **Hours of service** (on by default, can be switched off). FMCSA rules for
  property carriers: a 30-minute break after 8 hours of driving and a 10-hour
  rest after 11. Without these, a 1,500-mile trip looks like 23 hours non-stop,
  and the weather for later checkpoints would be read for the wrong time of day.
  Stops are shown on the map and in the checkpoint list.

### 3. Weather at the ETA

Open-Meteo's hourly forecast gives wind speed (mph), rain + showers (in) and
snowfall (in) (`providers/open_meteo.py`, `domain/weather.py`):

- Wind is an instantaneous value at each hour, so it is interpolated between
  the two hours around the ETA.
- Rain and snow are totals over the *preceding* hour, so the app reads the
  hour that contains the ETA (14:20 → the 14:00–15:00 total, stamped 15:00).
  That total is the rate in inches per hour the rules ask for.
- Values are rounded to the precision shown (0.1 mph, 0.01 in/hr) *before*
  the rules run, so the number on screen is exactly the number classified.
- Wind uses sustained 10 m wind speed, as the thresholds are written. Gusts
  are shown in the popup but not scored.

### 4. Risk rules

`domain/risk.py`, tested at every band edge in `tests/test_risk.py`:

| Level | Wind (mph) | Rain (in/hr) | Snow (in/hr) |
|---|---|---|---|
| Low | < 25 | < 0.10 | < 0.5 |
| Moderate | 25 – < 35 | 0.10 – < 0.25 | 0.5 – < 1.0 |
| High | 35 – < 45 | 0.25 – < 0.50 | 1.0 – < 2.0 |
| Severe | 45 – < 55 | 0.50 – 1.00 | 2.0 – 3.0 |
| No Travel | ≥ 55 | > 1.00 | > 3.0 |

Load rules: ≥ 55 mph is No Travel for any load; 45–54 mph with **more than**
30,000 lb is No Travel; 35–44 mph with **more than** 40,000 lb is Severe. A
checkpoint's level is the worst of wind, rain and snow, and its popup says which
hazard set it ("Wind 38.0 mph with a 42,000 lb load").

Band edges: the brief writes "25–34 mph" but forecasts have decimals, so each
band includes its lower edge and stops at the next band's edge (34.9 mph is
Moderate). The top band follows the brief's symbol: wind "≥ 55" includes 55,
rain "> 1.00" and snow "> 3.0" do not.

### 5. Recommendation

`domain/scoring.py`. Each checkpoint stands for the road nearest to it
(half-way to each neighbour), so miles per level add up to the route length.
Average risk is the mile-weighted mean level (Low = 0 … No Travel = 4).

Routes are ranked by the brief's order: fewest Severe miles, fewest High miles,
lowest average risk, shortest travel time (including rest stops). I made two
interpretations, and both are deliberate and tested:

1. **No Travel miles come first.** No Travel is stricter than Severe, so a route
   with any No Travel miles never beats one without.
2. **Average risk has a tolerance of 0.25 of a level.** Average risk is a
   decimal, so two routes almost never tie on it exactly. Compared strictly, the
   last step (travel time) would never decide anything, which contradicts
   "balancing weather risk and travel time". On real data the strict order
   recommended a 20-hour detour over a 7-hour I-80 trip because 50 of 439 miles
   had Moderate (25 mph) wind. So routes within 0.25 of the lowest average count
   as equally safe, and the fastest of them wins. Severe and High miles stay
   strict. `AVERAGE_RISK_TOLERANCE = 0` gives the strictly lexicographic order.

The UI explains every pick in words: "Route A is recommended. Routes C and B
tie with it on Severe miles and High miles, and their average risk is within
0.25 of the lowest, so the shortest travel time decides: 7h 23m vs 11h 14m (C)
and 11h 21m (B)."

If even the best route has Severe or No Travel miles, a warning suggests using
the slider to find a calmer departure.

### 6. Map and heatmap

- **MapLibre GL** (WebGL) with free OpenFreeMap vector tiles. Routes,
  checkpoints and stops are GeoJSON layers, so selecting a route is a style
  change, not a redraw.
- **Heatmap.** The server builds a grid over the trip corridor (≤ 32 cells
  across, regular in Web Mercator so it lines up with the map exactly) and
  returns wind, rain, snow and load-adjusted risk for each corridor cell for
  T+0 … T+48 h. The browser paints one pixel per cell into a tiny image,
  upscales it with bilinear smoothing and hands it to MapLibre as an image
  source. Moving the slider repaints a ~32×32 image, well under a millisecond,
  so scrubbing and playback stay smooth at any zoom. Cells outside the corridor
  are transparent, so the field fades out at the edges. Colours sit on the
  brief's thresholds, so the legend doubles as the rule table.
- **Truck marker.** Each route line carries a time for every vertex (a stop
  appears twice: arrival and departure), so the slider also moves a truck
  along the selected route and shows whether it is driving, resting or there.
- **Progressive loading.** Routes and checkpoints arrive first; the heatmap
  follows in a second request.

### 7. Speed and API limits

| Service | Use | Limit | What the app does |
|---|---|---|---|
| OSRM demo server | routes | 1 request/second, car profile only | process-wide throttle; routes cached 1 h |
| Open-Meteo | hourly forecast | free tier ≈ 600 calls/min, 10,000/day; each location counts | points snapped to a 0.1° grid (~7 mi) and de-duplicated, 100 locations per request, 4 requests in parallel, cached 30 min (a typical plan is 100–300 locations) |
| Photon | place search | fair use | called from the browser after a 350 ms pause, 3+ characters; falls back to the server's `/api/geocode` (cached 1 day); "lat, lon" is parsed locally; limited to the continental US and to towns, streets and addresses (rivers and parks are left out, so "North Platte" finds the city) |
| OpenFreeMap | map tiles | free, no key | — |

Base URLs and the Open-Meteo key are environment settings (`OSRM_BASE_URL`,
`OPEN_METEO_BASE_URL`, `OPEN_METEO_API_KEY`, `PHOTON_BASE_URL`), so a
self-hosted OSRM or a paid weather plan (`https://customer-api.open-meteo.com`
plus a key) needs no code change. The cache is
Django's file cache, shared by all workers on one machine.

**On free hosting the server's own requests get refused.** Render's free
services share one outgoing IP with many other apps. On the hosted copy,
Open-Meteo answers that IP with HTTP 429 (its free limit is per IP), and Photon
refuses the connection. `GET /api/health?deep=1` shows this. So:

- **Place search** runs in the browser, straight to Photon (it allows
  cross-origin calls), with the server as a fallback.
- **Weather uses a browser relay.** When Open-Meteo rate-limits the server, the
  plan or heatmap call answers 503 with the exact Open-Meteo requests to make
  and a one-time token. The browser makes them from its own IP and posts the
  results to `POST /api/weather-relay`, then retries the call. The server only
  accepts the cells it asked for under that token, checks the hours match and
  every value is physically possible, and caches them. Parsing, the ETA
  interpolation and all the risk scoring still happen in Python. Without a rate
  limit (locally, or with a paid key) the relay never runs.

## Deploying

`render.yaml` is a Render Blueprint for the free plan: one Docker web service
that builds the React app, serves it with WhiteNoise, and serves the API with
gunicorn. `DJANGO_SECRET_KEY` is generated by Render. The free plan sleeps
after 15 idle minutes, so the first request after a pause takes about a minute.

Environment: `DJANGO_DEBUG` (default on; the image sets it off),
`DJANGO_SECRET_KEY` (required when debug is off), `DJANGO_ALLOWED_HOSTS`
(Render's host name is added automatically), `DJANGO_SSL_REDIRECT` (default
on when debug is off; set `0` to run the image over plain HTTP locally),
`TRUCK_MAX_SPEED_MPH`.

`GET /api/health` is the health check. `GET /api/health?deep=1` also makes one
small request to each outside service from the server and reports the status,
time and any error, which shows at once whether a host's network can reach them.

## Known gaps and next steps

- **Car routing.** The public OSRM server has no truck profile, so routes ignore
  bridge heights, weight limits and hazmat restrictions. OpenRouteService's
  `driving-hgv` profile (free key) would fix that behind the same provider interface.
- **Forecast, not observations.** The app uses forecast models only; it doesn't
  know about road closures, chain laws or current alerts (the NWS alerts API
  would be the next addition).
- **Simplified hours of service.** No 14-hour window (never binding without
  other on-duty time), no 60/70-hour weekly limit, and the trip starts with a
  fresh driver. Rest stops are placed by time, not at real truck stops.
- **Time zones.** ETAs show in the browser's time zone, not each checkpoint's local zone.
- **Departure window.** Up to 7 days ahead, so the whole trip stays inside
  Open-Meteo's 16-day forecast.
- **Shared rate limits.** The free APIs are shared, so the hosted copy leans on
  the browser relay above. Relayed values are range-checked but still trusted,
  so a browser could feed itself, or other users of the same cells for up to 30
  minutes, wrong weather. A paid Open-Meteo key (or any host with its own IP)
  removes the relay, and a small Redis cache is the next step for production.
- **Via-point variants** are a heuristic: they can't find a route that doesn't
  pass near the probe points, and on corridors with a single sensible road
  (I-80 across Wyoming) the only alternatives can be long detours.

## Built with

Django 6.1 + Django REST framework, React 19 + TypeScript + Vite, MapLibre GL.
I built this with Claude Code as a pair-programming assistant and reviewed and
tested what it produced.
