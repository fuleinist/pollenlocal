"""Stdlib HTTP server and pure request router for pollenlocal."""

from __future__ import annotations

import json
import mimetypes
import time
import urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from pollenlocal import __version__, drying, model
from pollenlocal import plan as plan_mod
from pollenlocal.geo import validate_coords
from pollenlocal.geocode import GeocodeClient
from pollenlocal.grass import GrassClient
from pollenlocal.store import CacheStore
from pollenlocal.traps import TrapStore, ValidationError, parse_csv_records
from pollenlocal.weather import WeatherClient, WeatherUnavailableError

JSON_HEADERS = {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}
API_ROUTES = {"/api/health", "/api/geocode", "/api/estimate", "/api/traps", "/api/traps/import"}


def _json_resp(status: int, payload: Any) -> tuple[int, dict[str, str], bytes]:
    return status, dict(JSON_HEADERS), json.dumps(payload, separators=(",", ":")).encode("utf-8")


def _score_row(
    row: dict[str, Any], grass_factor: float | None, trap: dict[str, Any] | None, offset_h: float
) -> tuple[float, bool]:
    raw = model.model_index(
        row["tempC"], row["rhPct"], row["precipMm"], row["windKmh"], row["blhM"], grass_factor
    )
    if trap is None:
        return round(raw, 2), False
    eff_age = float(trap["ageDays"]) + max(0.0, offset_h / 24.0)
    idx, anchored, _ = model.anchor_index(raw, trap["count"], trap["distanceKm"], eff_age)
    return round(idx, 2), anchored


def _build_sources(
    wx: dict[str, Any], grass: dict[str, Any], traps_updated: str | None, anchored: bool
) -> list[dict[str, Any]]:
    w_src: dict[str, Any] = {
        "name": "Open-Meteo forecast", "url": "https://open-meteo.com/",
        "fetchedAt": wx["fetchedAt"], "stale": wx["stale"],
    }
    if wx["stale"]:
        w_src["cacheAgeSeconds"] = wx["cacheAgeSeconds"]
    return [
        w_src,
        {
            "name": "OSM Overpass grass cover", "url": "https://overpass-api.de/",
            "fetchedAt": grass.get("fetchedAt"),
            "stale": bool(grass.get("stale", grass["source"] == "unavailable")),
        },
        {
            "name": "AusPollen trap store", "url": "local",
            "fetchedAt": traps_updated, "stale": not anchored,
        },
    ]


class PollenApp:
    """Testable HTTP application dispatching JSON API and optional static assets."""

    def __init__(
        self,
        weather: WeatherClient | None = None,
        geocode: GeocodeClient | None = None,
        grass: GrassClient | None = None,
        traps: TrapStore | None = None,
        cache: CacheStore | None = None,
        static_dir: Path | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.cache = cache if cache is not None else CacheStore()
        self.weather = weather or WeatherClient(cache=self.cache)
        self.geocode = geocode or GeocodeClient(cache=self.cache)
        self.grass = grass or GrassClient(cache=self.cache)
        self.traps = traps or TrapStore()
        self.static_dir = static_dir or (Path(__file__).resolve().parent.parent / "static")
        self._clock = clock or time.time
        self._grass_status = "unavailable"

    def handle(
        self, method: str, path: str, query: str = "", body: bytes = b""
    ) -> tuple[int, dict[str, str], bytes]:
        """Dispatch one HTTP request and return (status, headers, body_bytes)."""
        params = urllib.parse.parse_qs(query, keep_blank_values=True)
        if method == "GET" and path == "/api/health":
            return _json_resp(200, {
                "ok": True,
                "version": __version__,
                "sources": {
                    "weather": "live", "geocode": "live",
                    "grass": self._grass_status, "traps": self.traps.count(),
                },
            })
        if method == "GET" and path == "/api/geocode":
            q = (params.get("q") or [""])[0]
            return _json_resp(200, self.geocode.search(q, now=self._clock()))
        if method == "GET" and path == "/api/estimate":
            return self._handle_estimate(params)
        if method == "GET" and path == "/api/traps":
            return _json_resp(200, self.traps.list_traps())
        if method == "POST" and path == "/api/traps/import":
            return self._handle_traps_import(body)
        if method == "GET" and not path.startswith("/api/"):
            return self._handle_static(path)
        return _json_resp(405 if path in API_ROUTES else 404, {"error": "Method not allowed." if path in API_ROUTES else "Not found."})

    def _handle_estimate(self, params: dict[str, list[str]]) -> tuple[int, dict[str, str], bytes]:
        try:
            lat, lon = validate_coords((params.get("lat") or [None])[0], (params.get("lon") or [None])[0])  # type: ignore[arg-type]
        except ValueError as exc:
            return _json_resp(400, {"error": str(exc)})

        label = ((params.get("label") or [""])[0]).strip() or f"{lat:.4f}, {lon:.4f}"
        now_ts = self._clock()
        now_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
        try:
            wx = self.weather.fetch(lat, lon, now=now_ts)
        except WeatherUnavailableError as exc:
            return _json_resp(503, {"error": str(exc)})

        grass = self.grass.lookup(lat, lon, now=now_ts)
        self._grass_status = "live" if grass["source"] != "unavailable" else "unavailable"
        trap = self.traps.nearest(lat, lon, now=now_dt)

        hours_out = [
            {"time": r["time"], "index": (v := _score_row(r, grass["factor"], trap, float(pos))[0]), "level": model.level_label(v)}
            for pos, r in enumerate(wx["hours"])
        ]
        plan_rows = [
            {
                "time": h["time"],
                "index": h["index"],
                "level": h["level"],
                "precipMm": r["precipMm"],
                "rhPct": r["rhPct"],
                "tempC": r["tempC"],
                "windKmh": r["windKmh"],
            }
            for h, r in zip(hours_out, wx["hours"])
        ]
        action_plan = plan_mod.build_plan(plan_rows)
        drying_windows = drying.build_windows(plan_rows)
        cur = wx["hours"][0]
        cur_idx, anchored = _score_row(cur, grass["factor"], trap, 0.0)
        hw = model.confidence_half_width(
            anchored, grass["factor"] is not None,
            trap["distanceKm"] if trap else None, trap["ageDays"] if trap else None,
        )
        day_scored = [
            {"time": r["time"], "index": _score_row(r, grass["factor"], trap, 0.0 if r["time"] <= cur["time"] else float(i))[0]}
            for i, r in enumerate(wx["dayRows"])
        ]
        traps_meta = self.traps.list_traps()
        args = (cur["tempC"], cur["rhPct"], cur["precipMm"], cur["windKmh"], cur["blhM"])
        return _json_resp(200, {
            "label": label, "lat": round(lat, 5), "lon": round(lon, 5),
            "generatedAt": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "index": cur_idx, "band": model.confidence_band(cur_idx, hw),
            "level": model.level_label(cur_idx), "anchored": anchored,
            "confidence": model.confidence_label(hw),
            "reason": model.build_reason(*args), "drivers": model.build_drivers(*args),
            "nearestTrap": trap,
            "grass": {"source": grass["source"], "factor": grass["factor"], "weight": grass["weight"]},
            "hours": hours_out, "days": model.summarize_days(day_scored),
            "plan": action_plan,
            "drying": drying_windows,
            "sources": _build_sources(wx, grass, traps_meta["updatedAt"], anchored),
        })

    def _handle_traps_import(self, body: bytes) -> tuple[int, dict[str, str], bytes]:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return _json_resp(400, {"error": "Invalid JSON body."})
        if not isinstance(payload, dict):
            return _json_resp(400, {"error": "Expected a JSON object body."})
        records = payload.get("records")
        if records is None and isinstance(payload.get("csv"), str):
            records = parse_csv_records(payload["csv"])
        try:
            res = self.traps.import_records(records, now=datetime.fromtimestamp(self._clock(), tz=timezone.utc))
        except ValidationError as exc:
            return _json_resp(400, {"error": str(exc)})
        return _json_resp(200, res)

    def _handle_static(self, path: str) -> tuple[int, dict[str, str], bytes]:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        if rel.startswith("static/"):
            rel = rel[len("static/"):]
        root = self.static_dir.resolve()
        target = (root / rel).resolve()
        if root in target.parents and target.is_file():
            ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            if ctype.startswith("text/"):
                ctype = f"{ctype}; charset=utf-8"
            return 200, {"Content-Type": ctype}, target.read_bytes()
        if path in ("", "/"):
            return _json_resp(200, {"ok": True, "service": "pollenlocal", "version": __version__, "ui": "not installed"})
        return _json_resp(404, {"error": "Not found."})


def create_server(
    host: str = "127.0.0.1", port: int = 8765, app: PollenApp | None = None
) -> ThreadingHTTPServer:
    """Create a ThreadingHTTPServer serving a PollenApp instance."""
    bound_app = app or PollenApp()

    class RequestHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch("POST")

        def _dispatch(self, method: str) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length > 0 else b""
            status, headers, payload = bound_app.handle(method, parsed.path, parsed.query, body)
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    return ThreadingHTTPServer((host, port), RequestHandler)
