"""Open-Meteo forecast client with 10s timeout, SQLite cache, and stale fallback."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable

from pollenlocal.store import CacheStore, DEFAULT_TTL_SECONDS

FORECAST_ENDPOINT = "https://api.open-meteo.com/v1/forecast"
WEATHER_TIMEOUT_S = 10.0
HOURLY_FIELDS = (
    "temperature_2m",
    "relative_humidity_2m",
    "precipitation",
    "wind_speed_10m",
    "boundary_layer_height",
)

HttpGetFn = Callable[[str, float], dict[str, Any]]


class WeatherUnavailableError(RuntimeError):
    """Raised when live weather fails and no cached forecast is available."""


def default_http_get(url: str, timeout: float = WEATHER_TIMEOUT_S) -> dict[str, Any]:
    """Fetch JSON over HTTP using stdlib urllib with a 10s timeout."""
    req = urllib.request.Request(
        url, headers={"User-Agent": "pollenlocal/0.1.0", "Accept": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _parse_hourly(raw: dict[str, Any]) -> list[dict[str, Any]]:
    hourly = raw.get("hourly")
    if not isinstance(hourly, dict):
        raise ValueError("Missing 'hourly' section in weather response.")
    times = hourly.get("time")
    if not isinstance(times, list) or not times:
        raise ValueError("Missing hourly timestamps in weather response.")

    temps = hourly.get("temperature_2m") or []
    rhs = hourly.get("relative_humidity_2m") or []
    precips = hourly.get("precipitation") or []
    winds = hourly.get("wind_speed_10m") or []
    blhs = hourly.get("boundary_layer_height") or []

    rows: list[dict[str, Any]] = []
    for i, ts in enumerate(times):
        t_val = temps[i] if i < len(temps) else None
        rh_val = rhs[i] if i < len(rhs) else None
        w_val = winds[i] if i < len(winds) else None
        if t_val is None or rh_val is None or w_val is None:
            continue
        p_val = precips[i] if i < len(precips) and precips[i] is not None else 0.0
        blh_val = blhs[i] if i < len(blhs) else None
        rows.append(
            {
                "time": str(ts),
                "tempC": float(t_val),
                "rhPct": float(rh_val),
                "precipMm": float(p_val),
                "windKmh": float(w_val),
                "blhM": None if blh_val is None else float(blh_val),
            }
        )
    if not rows:
        raise ValueError("No valid hourly rows in weather response.")
    return rows


def select_window(
    rows: list[dict[str, Any]],
    utc_offset_s: int = 0,
    now: float | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Select 48 hours from the current local hour and all rows from today onward."""
    now_ts = time.time() if now is None else float(now)
    local_dt = datetime.fromtimestamp(now_ts + utc_offset_s, tz=timezone.utc)
    cur_hour = local_dt.strftime("%Y-%m-%dT%H:00")
    today = cur_hour[:10]

    start_idx = 0
    for idx, row in enumerate(rows):
        if row["time"] >= cur_hour:
            start_idx = idx
            break
    else:
        start_idx = max(0, len(rows) - 48)

    if start_idx + 48 <= len(rows):
        hours_48 = rows[start_idx : start_idx + 48]
    else:
        hours_48 = rows[max(0, len(rows) - 48) :]

    day_rows = [row for row in rows if row["time"][:10] >= today] or rows
    return hours_48, day_rows


class WeatherClient:
    """Fetches hourly weather from Open-Meteo with SQLite caching and stale fallback."""

    def __init__(
        self,
        cache: CacheStore | None = None,
        http_get: HttpGetFn | None = None,
        timeout_s: float = WEATHER_TIMEOUT_S,
        ttl_s: float = DEFAULT_TTL_SECONDS,
    ) -> None:
        self._cache = cache
        self._http_get = http_get or default_http_get
        self._timeout_s = float(timeout_s)
        self._ttl_s = float(ttl_s)

    def fetch(
        self, lat: float, lon: float, now: float | None = None
    ) -> dict[str, Any]:
        """Return parsed weather rows plus provenance metadata, or raise on hard failure."""
        now_ts = time.time() if now is None else float(now)
        cache_key = f"weather:{lat:.3f},{lon:.3f}"
        cached = (
            self._cache.get(cache_key, max_age_s=self._ttl_s, now=now_ts)
            if self._cache is not None
            else None
        )
        if cached is not None and not cached["stale"]:
            return self._build_result(
                cached["payload"], cached["fetchedAt"], False, cached["ageSeconds"], now_ts
            )

        params = urllib.parse.urlencode(
            {
                "latitude": f"{lat:.5f}",
                "longitude": f"{lon:.5f}",
                "hourly": ",".join(HOURLY_FIELDS),
                "wind_speed_unit": "kmh",
                "timezone": "auto",
                "forecast_days": 8,
            }
        )
        url = f"{FORECAST_ENDPOINT}?{params}"
        try:
            raw = self._http_get(url, self._timeout_s)
            rows = _parse_hourly(raw)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as exc:
            if cached is not None:
                return self._build_result(
                    cached["payload"],
                    cached["fetchedAt"],
                    True,
                    cached["ageSeconds"],
                    now_ts,
                )
            raise WeatherUnavailableError(
                f"Open-Meteo forecast unavailable: {exc}"
            ) from exc

        stored = {
            "utc_offset_seconds": int(raw.get("utc_offset_seconds", 0) or 0),
            "timezone": str(raw.get("timezone", "UTC")),
            "rows": rows,
        }
        if self._cache is not None:
            meta = self._cache.set(cache_key, stored, now=now_ts)
            fetched_at = meta["fetchedAt"]
        else:
            fetched_at = datetime.fromtimestamp(now_ts, tz=timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
        return self._build_result(stored, fetched_at, False, 0.0, now_ts)

    def _build_result(
        self,
        stored: dict[str, Any],
        fetched_at: str,
        stale: bool,
        age_seconds: float,
        now_ts: float,
    ) -> dict[str, Any]:
        hours_48, day_rows = select_window(
            stored["rows"], int(stored.get("utc_offset_seconds", 0)), now=now_ts
        )
        return {
            "timezone": stored.get("timezone", "UTC"),
            "utcOffsetSeconds": int(stored.get("utc_offset_seconds", 0)),
            "hours": hours_48,
            "dayRows": day_rows,
            "fetchedAt": fetched_at,
            "stale": stale,
            "cacheAgeSeconds": round(age_seconds, 2),
        }
