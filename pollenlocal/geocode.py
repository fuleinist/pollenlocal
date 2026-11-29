"""Open-Meteo suburb geocoding client (Australia, keyless) with SQLite cache."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from pollenlocal.store import CacheStore, DEFAULT_TTL_SECONDS

GEOCODE_ENDPOINT = "https://geocoding-api.open-meteo.com/v1/search"
GEOCODE_TIMEOUT_S = 10.0
MAX_RESULTS = 5

HttpGetFn = Callable[[str, float], dict[str, Any]]


def default_http_get(url: str, timeout: float = GEOCODE_TIMEOUT_S) -> dict[str, Any]:
    """Fetch JSON over HTTP using stdlib urllib with a strict timeout."""
    req = urllib.request.Request(
        url, headers={"User-Agent": "pollenlocal/0.1.0", "Accept": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _normalize_results(raw: dict[str, Any]) -> list[dict[str, Any]]:
    rows = raw.get("results") or []
    out: list[dict[str, Any]] = []
    for item in rows[:MAX_RESULTS]:
        try:
            lat = round(float(item["latitude"]), 5)
            lon = round(float(item["longitude"]), 5)
        except (KeyError, TypeError, ValueError):
            continue
        out.append(
            {
                "name": str(item.get("name", "")).strip(),
                "state": str(item.get("admin1", "")).strip(),
                "lat": lat,
                "lon": lon,
            }
        )
    return out


class GeocodeClient:
    """Queries Open-Meteo geocoding API for Australian locations."""

    def __init__(
        self,
        cache: CacheStore | None = None,
        http_get: HttpGetFn | None = None,
        timeout_s: float = GEOCODE_TIMEOUT_S,
        ttl_s: float = DEFAULT_TTL_SECONDS,
    ) -> None:
        self._cache = cache
        self._http_get = http_get or default_http_get
        self._timeout_s = float(timeout_s)
        self._ttl_s = float(ttl_s)

    def search(self, query: str, now: float | None = None) -> dict[str, Any]:
        """Search Australian suburbs/towns by name; fail soft with empty results."""
        clean = query.strip()
        if not clean:
            return {"query": "", "source": "open-meteo", "results": []}

        cache_key = f"geocode:au:{clean.lower()}"
        cached = (
            self._cache.get(cache_key, max_age_s=self._ttl_s, now=now)
            if self._cache is not None
            else None
        )
        if cached is not None and not cached["stale"]:
            return {
                "query": clean,
                "source": "open-meteo",
                "results": cached["payload"],
            }

        params = urllib.parse.urlencode(
            {
                "name": clean,
                "count": MAX_RESULTS,
                "language": "en",
                "format": "json",
                "countryCode": "AU",
            }
        )
        url = f"{GEOCODE_ENDPOINT}?{params}"
        try:
            raw = self._http_get(url, self._timeout_s)
            results = _normalize_results(raw)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError):
            if cached is not None:
                return {
                    "query": clean,
                    "source": "open-meteo",
                    "stale": True,
                    "cacheAgeSeconds": cached["ageSeconds"],
                    "results": cached["payload"],
                }
            return {"query": clean, "source": "unavailable", "results": []}

        if self._cache is not None:
            self._cache.set(cache_key, results, now=now)
        return {"query": clean, "source": "open-meteo", "results": results}
