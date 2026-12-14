import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _isolated_cache(settings):
    """Tests use an in-memory cache and never wait for the OSRM rate limit."""
    settings.CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "OPTIONS": {"MAX_ENTRIES": 20000}}
    }
    settings.OSRM_MIN_INTERVAL_S = 0
    cache.clear()
    yield
    cache.clear()
