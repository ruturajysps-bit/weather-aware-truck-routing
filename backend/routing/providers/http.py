"""One shared HTTP session for the third-party APIs."""

from __future__ import annotations

import threading

import requests
from django.conf import settings
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

_local = threading.local()


class ProviderError(Exception):
    """A third-party service failed or refused the request. `message` is safe to show users."""

    def __init__(self, message: str, *, status: int = 502):
        super().__init__(message)
        self.message = message
        self.status = status


def session() -> requests.Session:
    """A per-thread session (requests.Session isn't guaranteed thread-safe)."""
    s = getattr(_local, "session", None)
    if s is None:
        s = requests.Session()
        s.headers["User-Agent"] = settings.HTTP_USER_AGENT
        retry = Retry(total=2, backoff_factor=0.5, status_forcelist=(502, 503, 504), allowed_methods=("GET",))
        s.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=8))
        s.mount("http://", HTTPAdapter(max_retries=retry, pool_maxsize=8))
        _local.session = s
    return s


def get_json(url: str, params: dict | None = None, *, timeout: float = 20.0, service: str = "provider"):
    try:
        resp = session().get(url, params=params, timeout=timeout)
    except requests.RequestException as exc:
        raise ProviderError(f"Could not reach the {service} service ({exc.__class__.__name__}).") from exc
    if resp.status_code == 429:
        raise ProviderError(f"The {service} service is rate-limiting us. Please try again in a minute.", status=503)
    if resp.status_code >= 500:
        raise ProviderError(f"The {service} service is having trouble (HTTP {resp.status_code}).")
    try:
        data = resp.json()
    except ValueError as exc:
        raise ProviderError(f"The {service} service sent a response we could not read.") from exc
    if resp.status_code >= 400:
        detail = data.get("reason") or data.get("message") if isinstance(data, dict) else None
        raise ProviderError(f"The {service} service rejected the request: {detail or resp.status_code}.", status=400)
    return data
