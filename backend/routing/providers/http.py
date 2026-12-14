"""One shared HTTP session for the third-party APIs."""

from __future__ import annotations

import logging
import socket
import threading
import time
from urllib.parse import urlsplit

import requests
from django.conf import settings
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger(__name__)
_local = threading.local()


class ProviderError(Exception):
    """A third-party service failed or refused the request. `message` is safe to show users."""

    def __init__(self, message: str, *, status: int = 502):
        super().__init__(message)
        self.message = message
        self.status = status


class RateLimited(ProviderError):
    """The service answered 429: this server's IP is over its free limit."""


def session() -> requests.Session:
    """A per-thread session (requests.Session isn't guaranteed thread-safe)."""
    s = getattr(_local, "session", None)
    if s is None:
        s = requests.Session()
        s.headers["User-Agent"] = settings.HTTP_USER_AGENT
        # Retry refused connections and 502/503/504, but not read timeouts: a slow
        # service would otherwise make one request wait three times as long.
        # Never wait out a Retry-After header: on a 429 Open-Meteo can ask for
        # hours, and the caller has a better plan (the browser relay).
        retry = Retry(
            total=2, connect=2, read=0, status=2, backoff_factor=0.5,
            status_forcelist=(502, 503, 504), allowed_methods=("GET",),
            respect_retry_after_header=False,
        )
        s.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=8))
        s.mount("http://", HTTPAdapter(max_retries=retry, pool_maxsize=8))
        _local.session = s
    return s


def get_json(url: str, params: dict | None = None, *, timeout: float = 20.0, service: str = "provider"):
    host = urlsplit(url).netloc
    start = time.monotonic()
    log.info("%s: GET %s", service, host)
    try:
        resp = session().get(url, params=params, timeout=timeout)
    except requests.RequestException as exc:
        log.warning("%s: GET %s failed after %.1f s: %s", service, host, time.monotonic() - start, exc)
        raise ProviderError(f"Could not reach the {service} service ({exc.__class__.__name__}).") from exc
    log.info("%s: %s answered %d in %.1f s", service, host, resp.status_code, time.monotonic() - start)
    if resp.status_code == 429:
        raise RateLimited(f"The {service} service is rate-limiting us. Please try again in a minute.", status=503)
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


def probe(url: str, params: dict | None = None, *, timeout: float = 8.0) -> dict:
    """One plain request (no retries) for the deep health check: status, time, or the exact error."""
    host = urlsplit(url).hostname or ""
    try:
        addrs = sorted({info[4][0] for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)})
    except OSError as exc:
        return {"ok": False, "error": f"DNS: {exc}"}
    start = time.monotonic()
    try:
        resp = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": settings.HTTP_USER_AGENT})
        result = {"ok": resp.ok, "status": resp.status_code}
    except requests.RequestException as exc:
        result = {"ok": False, "error": f"{exc.__class__.__name__}: {exc}"[:300]}
    result["ms"] = round((time.monotonic() - start) * 1000)
    result["addresses"] = addrs[:4]
    return result
