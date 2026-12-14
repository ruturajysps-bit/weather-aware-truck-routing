import logging

from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from django.conf import settings

from ..providers import open_meteo, osrm, photon
from ..providers.http import ProviderError, probe
from ..services.heatmap import plan_heatmap
from ..services.planner import PlanError, TripRequest, plan_trip
from .serializers import PlanRequestSerializer

log = logging.getLogger(__name__)


MAX_RELAY_BYTES = 12 * 1024 * 1024


def _error(message: str, status: int) -> Response:
    return Response({"error": message}, status=status)


def _weather_needed(exc: open_meteo.WeatherNeeded) -> Response:
    """503 with the Open-Meteo requests the browser should make for us (see open_meteo.py)."""
    return Response(
        {
            "error": "The weather service is rate-limiting this server. Fetching the forecast from your browser instead.",
            "weather_relay": open_meteo.relay_request(exc),
        },
        status=503,
    )


class HealthView(APIView):
    """GET /api/health -> {"ok": true}. With ?deep=1 it also tries each outside service from this server."""

    def get(self, request: Request) -> Response:
        if request.query_params.get("deep") != "1":
            return Response({"ok": True})
        osrm.throttle()
        services = {
            "routing": probe(f"{settings.OSRM_BASE_URL}/route/v1/driving/-96.80,32.78;-97.33,32.76", {"overview": "false"}),
            "weather": probe(f"{settings.OPEN_METEO_BASE_URL}/v1/forecast", {"latitude": 32.78, "longitude": -96.80, "hourly": "wind_speed_10m", "forecast_days": 1}),
            "place_search": probe(f"{settings.PHOTON_BASE_URL}/api/", {"q": "Dallas", "limit": 1}),
        }
        return Response({"ok": all(s["ok"] for s in services.values()), "services": services})


class GeocodeView(APIView):
    """GET /api/geocode?q=dallas -> [{label, lat, lon}, ...]"""

    def get(self, request: Request) -> Response:
        query = request.query_params.get("q", "").strip()
        if len(query) < 2:
            return Response({"results": []})
        if len(query) > 200:
            return _error("Search text is too long.", 400)
        try:
            return Response({"results": photon.search(query)})
        except ProviderError as exc:
            return _error(exc.message, exc.status)


class PlanView(APIView):
    """POST /api/plans -> three routes with checkpoints, risk and a recommendation."""

    def post(self, request: Request) -> Response:
        s = PlanRequestSerializer(data=request.data)
        if not s.is_valid():
            return Response({"error": _first_error(s.errors), "fields": s.errors}, status=400)
        v = s.validated_data
        req = TripRequest(
            origin=(v["origin"]["lat"], v["origin"]["lon"]),
            destination=(v["destination"]["lat"], v["destination"]["lon"]),
            origin_label=v["origin"]["label"],
            destination_label=v["destination"]["label"],
            departure=v["departure"],
            load_lb=v["load_lb"],
            interval_mi=int(v["interval_mi"]),
            hos=v["hos"],
        )
        try:
            return Response(plan_trip(req))
        except open_meteo.WeatherNeeded as exc:
            return _weather_needed(exc)
        except (PlanError, ProviderError) as exc:
            return _error(exc.message, exc.status)


class HeatmapView(APIView):
    """GET /api/plans/<id>/heatmap -> hourly wind, rain, snow and risk over the corridor."""

    def get(self, request: Request, plan_id: str) -> Response:
        try:
            return Response(plan_heatmap(plan_id))
        except open_meteo.WeatherNeeded as exc:
            return _weather_needed(exc)
        except (PlanError, ProviderError) as exc:
            return _error(exc.message, exc.status)


class WeatherRelayView(APIView):
    """POST /api/weather-relay {token, results} -> forecasts the browser fetched when we were rate-limited."""

    def post(self, request: Request) -> Response:
        if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_RELAY_BYTES:
            return _error("The weather data is too large.", 413)
        token = request.data.get("token")
        if not isinstance(token, str) or len(token) != 32 or not token.isalnum():
            return _error("Missing or invalid weather request token.", 400)
        try:
            return Response({"stored": open_meteo.store_relayed(token, request.data.get("results"))})
        except ProviderError as exc:
            return _error(exc.message, exc.status)


def _first_error(errors) -> str:
    """The first human-readable message in a DRF error tree."""
    if isinstance(errors, dict):
        for field, value in errors.items():
            msg = _first_error(value)
            if msg:
                return msg if field == "non_field_errors" else f"{field.replace('_', ' ')}: {msg}"
    if isinstance(errors, list) and errors:
        return _first_error(errors[0])
    return str(errors) if errors else ""
