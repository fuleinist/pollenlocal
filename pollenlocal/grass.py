"""OSM Overpass grass-cover lookup with <8s soft failure and honest fallback."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from pollenlocal.geo import bbox_around
from pollenlocal.model import NEUTRAL_GRASS_WEIGHT, clamp
from pollenlocal.store import CacheStore, DEFAULT_TTL_SECONDS

OVERPASS_ENDPOINT = "https://overpass-api.de/api/interpreter"
GRASS_TIMEOUT_S = 4.0
GRASS_RADIUS_KM = 2.0

HttpPostFn = Callable[[str, bytes, float], dict[str, Any]]


def default_http_post(
    url: str, data: bytes, timeout: float = GRASS_TIMEOUT_S
) -> dict[str, Any]:
    """POST form data to Overpass API and parse JSON with a strict timeout."""
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "User-Agent": "pollenlocal/0.1.0",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _build_query(lat: float, lon: float, timeout_s: int) -> str:
    south, west, north, east = bbox_around(lat, lon, GRASS_RADIUS_KM)
    box = f"{south:.4f},{west:.4f},{north:.4f},{east:.4f}"
    return (
        f"[out:json][timeout:{timeout_s}];"
        f"("
        f'way["landuse"~"grass|meadow|pasture|farmland"]({box});'
        f'way["leisure"="park"]({box});'
        f'relation["landuse"~"grass|meadow|pasture"]({box});'
        f");"
        f"out count;"
    )


def _extract_factor(raw: dict[str, Any]) -> float | None:
    elements = raw.get("elements")
    if not isinstance(elements, list) or not elements:
        return None
    tags = elements[0].get("tags") if isinstance(elements[0], dict) else None
    if not isinstance(tags, dict) or "total" not in tags:
        return None
    total = int(tags["total"])
    if total < 0:
        return None
    return round(clamp(0.2 + 0.8 * min(1.0, total / 40.0), 0.2, 1.0), 2)


def _unavailable() -> dict[str, Any]:
    return {
        "source": "unavailable",
        "factor": None,
        "weight": NEUTRAL_GRASS_WEIGHT,
        "fetchedAt": None,
        "stale": True,
    }


class GrassClient:
    """Queries OSM Overpass for nearby grass cover; fails soft under 8 seconds."""

    def __init__(
        self,
        cache: CacheStore | None = None,
        http_post: HttpPostFn | None = None,
        timeout_s: float = GRASS_TIMEOUT_S,
        ttl_s: float = DEFAULT_TTL_SECONDS,
    ) -> None:
        self._cache = cache
        self._http_post = http_post or default_http_post
        self._timeout_s = min(7.0, max(0.5, float(timeout_s)))
        self._ttl_s = float(ttl_s)

    def lookup(
        self, lat: float, lon: float, now: float | None = None
    ) -> dict[str, Any]:
        """Return grass cover metadata or honest unavailable fallback."""
        cache_key = f"grass:{lat:.2f},{lon:.2f}"
        cached = (
            self._cache.get(cache_key, max_age_s=self._ttl_s, now=now)
            if self._cache is not None
            else None
        )
        if cached is not None and not cached["stale"]:
            data = dict(cached["payload"])
            data["fetchedAt"] = cached["fetchedAt"] if data["source"] != "unavailable" else None
            data["stale"] = data["source"] == "unavailable"
            return data

        query_text = _build_query(lat, lon, max(1, int(self._timeout_s)))
        body = urllib.parse.urlencode({"data": query_text}).encode("utf-8")
        try:
            raw = self._http_post(OVERPASS_ENDPOINT, body, self._timeout_s)
            factor = _extract_factor(raw)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError):
            factor = None

        if factor is None:
            if cached is not None and cached["payload"].get("source") != "unavailable":
                stale_data = dict(cached["payload"])
                stale_data["fetchedAt"] = cached["fetchedAt"]
                stale_data["stale"] = True
                stale_data["cacheAgeSeconds"] = cached["ageSeconds"]
                return stale_data
            fallback = _unavailable()
            if self._cache is not None:
                self._cache.set(cache_key, fallback, now=now)
            return fallback

        result = {
            "source": "osm-overpass",
            "factor": factor,
            "weight": factor,
            "fetchedAt": None,
            "stale": False,
        }
        if self._cache is not None:
            meta = self._cache.set(cache_key, result, now=now)
            result["fetchedAt"] = meta["fetchedAt"]
        return result
