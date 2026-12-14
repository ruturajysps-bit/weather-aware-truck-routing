from django.urls import path

from . import views

urlpatterns = [
    path("health", views.HealthView.as_view()),
    path("geocode", views.GeocodeView.as_view()),
    path("plans", views.PlanView.as_view()),
    path("plans/<str:plan_id>/heatmap", views.HeatmapView.as_view()),
    path("weather-relay", views.WeatherRelayView.as_view()),
]
