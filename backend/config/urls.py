"""API under /api/. Everything else is the React app, served by WhiteNoise."""

from django.urls import include, path

urlpatterns = [
    path("api/", include("routing.api.urls")),
]
