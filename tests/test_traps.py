"""Offline unit tests for pollenlocal.traps."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from pollenlocal.traps import (
    TrapStore,
    ValidationError,
    make_station_id,
    parse_csv_records,
)

NOW = datetime(2026, 11, 30, 6, 0, 0, tzinfo=timezone.utc)


class TestTraps(unittest.TestCase):
    def test_empty_store_does_not_create_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "traps.json"
            store = TrapStore(path)
            self.assertFalse(path.exists())
            self.assertFalse(path.parent.exists())
            snap = store.list_traps()
            self.assertEqual(snap, {"updatedAt": None, "count": 0, "stations": []})
            self.assertIsNone(store.nearest(-37.91482, 144.75089, now=NOW))

    def test_import_merge_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "traps.json"
            store = TrapStore(path)
            res1 = store.import_records(
                [
                    {
                        "name": "Melbourne Uni",
                        "city": "Melbourne",
                        "lat": -37.7983,
                        "lon": 144.9610,
                        "count": 42,
                        "observedAt": "2026-11-30T01:00:00Z",
                        "source": "manual",
                        "url": "https://example.org/melb",
                    }
                ],
                now=NOW,
            )
            self.assertEqual(res1, {"imported": 1, "total": 1})
            # Re-import same station with updated count merges on id
            res2 = store.import_records(
                [
                    {
                        "name": "Melbourne Uni",
                        "city": "Melbourne",
                        "lat": -37.7983,
                        "lon": 144.9610,
                        "count": 88,
                        "observedAt": "2026-11-30T05:00:00Z",
                        "source": "manual",
                        "url": "",
                    }
                ],
                now=NOW,
            )
            self.assertEqual(res2, {"imported": 1, "total": 1})

            reloaded = TrapStore(path)
            self.assertEqual(reloaded.count(), 1)
            st = reloaded.list_traps()["stations"][0]
            self.assertEqual(st["id"], make_station_id("Melbourne Uni", -37.7983, 144.9610))
            self.assertEqual(st["count"], 88.0)

    def test_atomic_batch_rejection_names_bad_field(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = TrapStore(Path(tmp) / "traps.json")
            valid = {
                "name": "Parkville",
                "lat": -37.79,
                "lon": 144.96,
                "count": 15,
                "observedAt": "2026-11-30T03:00:00Z",
            }
            for bad_field, bad_rec in [
                ("name", {**valid, "name": ""}),
                ("lat", {**valid, "lat": 120}),
                ("lon", {**valid, "lon": "oops"}),
                ("count", {**valid, "count": -5}),
                ("observedAt", {**valid, "observedAt": "not-a-date"}),
            ]:
                with self.assertRaises(ValidationError) as ctx:
                    store.import_records([valid, bad_rec], now=NOW)
                self.assertIn(bad_field, str(ctx.exception))
            self.assertEqual(store.count(), 0)

    def test_csv_parsing(self) -> None:
        csv_text = (
            "name,city,lat,lon,count,observedAt,source,url\n"
            "Geelong,Geelong,-38.1499,144.3617,65,2026-11-30T02:00:00Z,csv,\n"
        )
        rows = parse_csv_records(csv_text)
        self.assertEqual(len(rows), 1)
        with tempfile.TemporaryDirectory() as tmp:
            store = TrapStore(Path(tmp) / "traps.json")
            res = store.import_records(rows, now=NOW)
            self.assertEqual(res, {"imported": 1, "total": 1})

    def test_nearest_prefers_fresh_over_stale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = TrapStore(Path(tmp) / "traps.json")
            store.import_records(
                [
                    {
                        "name": "Very Close Stale",
                        "lat": -37.915,
                        "lon": 144.751,
                        "count": 10,
                        "observedAt": "2026-11-10T00:00:00Z",
                    },
                    {
                        "name": "Nearby Fresh",
                        "lat": -37.93,
                        "lon": 144.75,
                        "count": 55,
                        "observedAt": "2026-11-30T04:00:00Z",
                    },
                ],
                now=NOW,
            )
            near = store.nearest(-37.91482, 144.75089, now=NOW)
            self.assertIsNotNone(near)
            assert near is not None
            self.assertEqual(near["name"], "Nearby Fresh")
            self.assertLess(near["distanceKm"], 3.0)
            self.assertIn(near["direction"], ("S", "SW", "SE"))


if __name__ == "__main__":
    unittest.main()
