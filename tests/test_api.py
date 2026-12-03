"""Offline unit tests for HTTP API, caching, and error handling (no sockets)."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pollenlocal.geocode import GeocodeClient
from pollenlocal.grass import GrassClient
from pollenlocal.server import PollenApp
from pollenlocal.store import CacheStore
from pollenlocal.traps import TrapStore
from pollenlocal.weather import WeatherClient

BASE_TS = datetime(2026, 11, 30, 0, 0, 0, tzinfo=timezone.utc).timestamp()


def fake_weather_payload(days: int = 8) -> dict[str, Any]:
    start = datetime(2026, 11, 30, 0, 0, 0)
    n = days * 24
    times = [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00") for i in range(n)]
    return {
        "utc_offset_seconds": 39600,
        "timezone": "Australia/Melbourne",
        "hourly": {
            "time": times,
            "temperature_2m": [26.0 + (i % 6) for i in range(n)],
            "relative_humidity_2m": [38.0 for _ in range(n)],
            "precipitation": [0.0 for _ in range(n)],
            "wind_speed_10m": [18.0 for _ in range(n)],
            "boundary_layer_height": [500.0 for _ in range(n)],
        },
    }


def _fail_http(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
    raise TimeoutError("simulated upstream timeout")


class TestAPI(unittest.TestCase):
    def _make_app(
        self,
        tmp_dir: str,
        weather_fn: Any = None,
        geocode_fn: Any = None,
        grass_fn: Any = None,
        now_box: list[float] | None = None,
    ) -> PollenApp:
        clock_box = now_box if now_box is not None else [BASE_TS]
        cache = CacheStore(":memory:")
        self.addCleanup(cache.close)
        wx = WeatherClient(cache=cache, http_get=weather_fn or (lambda u, t: fake_weather_payload()))
        geo = GeocodeClient(
            cache=cache,
            http_get=geocode_fn
            or (
                lambda u, t: {
                    "results": [
                        {
                            "name": "Point Cook",
                            "admin1": "Victoria",
                            "latitude": -37.91482,
                            "longitude": 144.75089,
                        }
                    ]
                }
            ),
        )
        grass = GrassClient(cache=cache, http_post=grass_fn or _fail_http)
        traps = TrapStore(Path(tmp_dir) / "traps.json")
        return PollenApp(
            weather=wx, geocode=geo, grass=grass, traps=traps, cache=cache, clock=lambda: clock_box[0]
        )

    def test_root_and_health(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = self._make_app(tmp)
            st_root, hdr_root, body_root = app.handle("GET", "/")
            self.assertEqual(st_root, 200)
            self.assertIn("text/html", hdr_root["Content-Type"])
            html = body_root.decode("utf-8")
            self.assertIn("pollenlocal", html)
            self.assertIn("Local index", html)

            st_js, hdr_js, _ = app.handle("GET", "/static/app.js")
            self.assertEqual(st_js, 200)
            self.assertIn("javascript", hdr_js["Content-Type"])

            st_h, hdr_h, body_h = app.handle("GET", "/api/health")
            self.assertEqual(st_h, 200)
            self.assertEqual(hdr_h["Cache-Control"], "no-store")
            data = json.loads(body_h)
            self.assertTrue(data["ok"])
            self.assertEqual(data["version"], "0.1.0")
            self.assertEqual(data["sources"]["traps"], 0)
            self.assertEqual(data["sources"]["grass"], "unavailable")

    def test_geocode_live_and_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = self._make_app(tmp)
            st, _, body = app.handle("GET", "/api/geocode", "q=Point%20Cook")
            self.assertEqual(st, 200)
            data = json.loads(body)
            self.assertEqual(data["source"], "open-meteo")
            self.assertEqual(data["results"][0]["state"], "Victoria")

            app_fail = self._make_app(tmp, geocode_fn=_fail_http)
            st2, _, body2 = app_fail.handle("GET", "/api/geocode", "q=Point%20Cook")
            self.assertEqual(st2, 200)
            data2 = json.loads(body2)
            self.assertEqual(data2["source"], "unavailable")
            self.assertEqual(data2["results"], [])

    def test_estimate_unanchored_then_anchored_after_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = self._make_app(tmp)
            q = "lat=-37.91482&lon=144.75089&label=Point%20Cook"
            st, _, body = app.handle("GET", "/api/estimate", q)
            self.assertEqual(st, 200)
            est1 = json.loads(body)
            self.assertEqual(est1["label"], "Point Cook")
            self.assertEqual(len(est1["hours"]), 48)
            self.assertEqual(len(est1["days"]), 7)
            self.assertFalse(est1["anchored"])
            self.assertIsNone(est1["nearestTrap"])
            self.assertEqual(est1["grass"], {"source": "unavailable", "factor": None, "weight": 0.6})
            width1 = est1["band"][1] - est1["band"][0]
            self.assertGreaterEqual(width1, 2.0)
            self.assertEqual(len(est1["sources"]), 3)

            # Import one trap ~2 km away
            imp_body = json.dumps(
                {
                    "records": [
                        {
                            "name": "Point Cook South",
                            "city": "Melbourne",
                            "lat": -37.932,
                            "lon": 144.751,
                            "count": 80,
                            "observedAt": "2026-11-29T22:00:00Z",
                            "source": "manual",
                            "url": "",
                        }
                    ]
                }
            ).encode("utf-8")
            st_imp, _, body_imp = app.handle("POST", "/api/traps/import", body=imp_body)
            self.assertEqual(st_imp, 200)
            self.assertEqual(json.loads(body_imp), {"imported": 1, "total": 1})

            st2, _, body2 = app.handle("GET", "/api/estimate", q)
            self.assertEqual(st2, 200)
            est2 = json.loads(body2)
            self.assertTrue(est2["anchored"])
            self.assertIsNotNone(est2["nearestTrap"])
            width2 = est2["band"][1] - est2["band"][0]
            self.assertLess(width2, width1)

    def test_bad_inputs_and_weather_503_and_stale_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = self._make_app(tmp)
            for bad_q in ("lat=abc&lon=144.7", "lat=95&lon=144.7", "lat=-37.9"):
                st, _, body = app.handle("GET", "/api/estimate", bad_q)
                self.assertEqual(st, 400)
                self.assertIn("error", json.loads(body))

            # Weather hard failure -> 503
            app_down = self._make_app(tmp, weather_fn=_fail_http)
            st503, _, body503 = app_down.handle("GET", "/api/estimate", "lat=-37.9&lon=144.7")
            self.assertEqual(st503, 503)
            self.assertIn("error", json.loads(body503))

            # Populate cache then advance clock beyond 15m and fail upstream -> stale 200
            now_box = [BASE_TS]
            calls = [0]

            def flaky_weather(url: str, timeout: float) -> dict[str, Any]:
                calls[0] += 1
                if calls[0] == 1:
                    return fake_weather_payload()
                raise TimeoutError("offline now")

            app_stale = self._make_app(tmp, weather_fn=flaky_weather, now_box=now_box)
            st_ok, _, _ = app_stale.handle("GET", "/api/estimate", "lat=-37.9&lon=144.7")
            self.assertEqual(st_ok, 200)
            now_box[0] += 1200.0
            st_stale, _, body_stale = app_stale.handle("GET", "/api/estimate", "lat=-37.9&lon=144.7")
            self.assertEqual(st_stale, 200)
            wx_src = json.loads(body_stale)["sources"][0]
            self.assertTrue(wx_src["stale"])
            self.assertGreater(wx_src["cacheAgeSeconds"], 900.0)

    def test_grass_live_and_bad_trap_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            grass_ok = lambda u, d, t: {"elements": [{"tags": {"total": "20"}}]}
            app = self._make_app(tmp, grass_fn=grass_ok)
            st, _, body = app.handle("GET", "/api/estimate", "lat=-37.9&lon=144.7")
            self.assertEqual(st, 200)
            est = json.loads(body)
            self.assertEqual(est["grass"]["source"], "osm-overpass")
            self.assertEqual(est["grass"]["factor"], 0.6)

            bad_body = json.dumps({"records": [{"name": "X", "lat": -37.9, "lon": 144.7, "count": -1, "observedAt": "2026-11-30T00:00:00Z"}]}).encode()
            st_bad, _, body_bad = app.handle("POST", "/api/traps/import", body=bad_body)
            self.assertEqual(st_bad, 400)
            self.assertIn("count", json.loads(body_bad)["error"])

    def test_estimate_includes_action_plan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = self._make_app(tmp)
            st, _, body = app.handle(
                "GET", "/api/estimate", "lat=-37.91482&lon=144.75089&label=Point%20Cook"
            )
            self.assertEqual(st, 200)
            est = json.loads(body)
            self.assertIn("plan", est)
            plan = est["plan"]
            self.assertEqual(plan["hoursScanned"], 48)
            self.assertEqual(len(plan["items"]), 4)
            self.assertEqual(
                {item["key"] for item in plan["items"]},
                {"medicine", "ventilation", "outdoor", "cleanup"},
            )
            self.assertTrue(plan["note"])

    def test_estimate_includes_drying_windows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = self._make_app(tmp)
            st, _, body = app.handle(
                "GET", "/api/estimate", "lat=-37.91482&lon=144.75089&label=Point%20Cook"
            )
            self.assertEqual(st, 200)
            est = json.loads(body)
            self.assertIn("drying", est)
            dry = est["drying"]
            self.assertEqual(dry["hoursChecked"], 48)
            self.assertTrue(dry["note"])
            self.assertIsInstance(dry["windows"], list)
            self.assertGreaterEqual(len(dry["windows"]), 1)
            self.assertLessEqual(len(dry["windows"]), 3)
            for win in dry["windows"]:
                self.assertEqual(
                    set(win.keys()),
                    {"start", "end", "hours", "score", "verdict", "rainMm", "pollenIndex", "reason"},
                )
                self.assertEqual(win["hours"], 3)
                self.assertIn(win["verdict"], {"good", "fair", "poor"})


if __name__ == "__main__":
    unittest.main()
