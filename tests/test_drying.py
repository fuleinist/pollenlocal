"""Offline unit tests for the pure 48-hour washing-line drying module."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from typing import Any

from pollenlocal import drying

REQUIRED_WINDOW_KEYS = {
    "start",
    "end",
    "hours",
    "score",
    "verdict",
    "rainMm",
    "pollenIndex",
    "reason",
}


def make_hours(
    start: str = "2026-11-30T00:00",
    count: int = 48,
    temp: float = 22.0,
    rh: float = 45.0,
    wind: float = 15.0,
    precip: float = 0.0,
    index: float = 2.0,
    overrides: dict[int, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Generate deterministic hourly rows for drying window tests."""
    base = datetime.strptime(start, "%Y-%m-%dT%H:%M")
    rows: list[dict[str, Any]] = []
    for i in range(count):
        ts = (base + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M")
        row: dict[str, Any] = {
            "time": ts,
            "index": float(index),
            "precipMm": float(precip),
            "rhPct": float(rh),
            "tempC": float(temp),
            "windKmh": float(wind),
        }
        if overrides and i in overrides:
            row.update(overrides[i])
        rows.append(row)
    return rows


class TestDrying(unittest.TestCase):
    def test_dry_power_bounds_and_formula(self) -> None:
        self.assertEqual(drying.dry_power(0.0, 100.0, 0.0), 0.0)
        self.assertEqual(drying.dry_power(35.0, 20.0, 40.0), 1.0)
        # temp=17.5 -> 0.5, rh=65 -> 0.5, wind=15 -> 0.5 => 0.5
        self.assertAlmostEqual(drying.dry_power(17.5, 65.0, 15.0), 0.5, places=6)

    def test_impaction_and_deposition(self) -> None:
        self.assertAlmostEqual(drying.impaction_factor(0.0), 0.6, places=6)
        self.assertAlmostEqual(drying.impaction_factor(15.0), 0.8, places=6)
        self.assertAlmostEqual(drying.impaction_factor(30.0), 1.0, places=6)
        self.assertAlmostEqual(drying.impaction_factor(60.0), 1.0, places=6)

        self.assertEqual(drying.deposition(0.0, 20.0), 0.0)
        self.assertEqual(drying.deposition(-2.0, 20.0), 0.0)
        self.assertAlmostEqual(drying.deposition(5.0, 15.0), 0.4, places=6)
        self.assertEqual(drying.deposition(12.0, 30.0), 1.0)

    def test_hour_score_rain_cutoff_and_formula(self) -> None:
        self.assertEqual(drying.hour_score(28.0, 30.0, 20.0, 0.06, 1.0), 0.0)
        at_threshold = drying.hour_score(28.0, 30.0, 20.0, 0.05, 1.0)
        self.assertGreater(at_threshold, 0.0)
        # Perfect dry power (1.0) with zero pollen -> 100.0
        self.assertAlmostEqual(drying.hour_score(30.0, 30.0, 30.0, 0.0, 0.0), 100.0, places=6)
        # Perfect dry power (1.0) with pollen=10, wind=30 -> dep=1.0 -> 100 * (1 - 0.7) = 30.0
        self.assertAlmostEqual(drying.hour_score(30.0, 30.0, 30.0, 0.0, 10.0), 30.0, places=6)

    def test_verdict_and_reason_thresholds(self) -> None:
        self.assertEqual(drying.verdict_for(0), "poor")
        self.assertEqual(drying.verdict_for(29), "poor")
        self.assertEqual(drying.verdict_for(30), "fair")
        self.assertEqual(drying.verdict_for(54), "fair")
        self.assertEqual(drying.verdict_for(55), "good")
        self.assertEqual(drying.verdict_for(100), "good")

        r_poor = drying.reason_for(25, 2.0, 0.3)
        r_pollen = drying.reason_for(45, 6.0, 0.8)
        r_fast = drying.reason_for(75, 2.0, 0.6)
        r_mild = drying.reason_for(45, 2.0, 0.5)
        self.assertIn("Humid, still air", r_poor)
        self.assertIn("Pollen is high", r_pollen)
        self.assertIn("Dry air and a steady breeze", r_fast)
        self.assertIn("Mild drying air", r_mild)
        for text in (r_poor, r_pollen, r_fast, r_mild):
            self.assertLessEqual(len(text.split()), 20)

    def test_short_input_never_raises(self) -> None:
        for count in (0, 1, 2):
            res = drying.build_windows(make_hours(count=count))
            self.assertEqual(res, {"windows": [], "hoursChecked": count, "note": drying.NOTE})

    def test_all_rain_returns_empty_windows(self) -> None:
        res = drying.build_windows(make_hours(count=12, precip=0.4))
        self.assertEqual(res["windows"], [])
        self.assertEqual(res["hoursChecked"], 12)
        self.assertEqual(res["note"], drying.NOTE)

    def test_rain_drops_overlapping_blocks_only(self) -> None:
        # 7 hours, rain only at index 3 -> blocks [0,1,2] and [4,5,6] survive
        rows = make_hours(count=7, overrides={3: {"precipMm": 0.2}})
        res = drying.build_windows(rows)
        self.assertEqual(len(res["windows"]), 2)
        starts = [w["start"] for w in res["windows"]]
        self.assertEqual(starts, ["2026-11-30T00:00", "2026-11-30T04:00"])
        for w in res["windows"]:
            self.assertEqual(set(w.keys()), REQUIRED_WINDOW_KEYS)
            self.assertEqual(w["hours"], 3)
            self.assertEqual(w["rainMm"], 0.0)

    def test_greedy_non_overlapping_and_tie_break(self) -> None:
        # Uniform dry conditions: all blocks tie on score, so greedy picks [0..2], [3..5], [6..8]
        rows = make_hours(count=12, temp=26.0, rh=35.0, wind=18.0, index=1.5)
        res = drying.build_windows(rows)
        self.assertEqual(len(res["windows"]), 3)
        self.assertEqual(
            [(w["start"], w["end"]) for w in res["windows"]],
            [
                ("2026-11-30T00:00", "2026-11-30T02:00"),
                ("2026-11-30T03:00", "2026-11-30T05:00"),
                ("2026-11-30T06:00", "2026-11-30T08:00"),
            ],
        )

    def test_picks_highest_score_and_skips_overlap(self) -> None:
        # Make hours 5, 6, 7 ideal; hours 4 and 8 slightly less ideal so [4..6] and [6..8] overlap [5..7]
        overrides = {
            4: {"tempC": 25.0, "rhPct": 35.0, "windKmh": 20.0, "index": 1.0},
            5: {"tempC": 30.0, "rhPct": 30.0, "windKmh": 30.0, "index": 0.0},
            6: {"tempC": 30.0, "rhPct": 30.0, "windKmh": 30.0, "index": 0.0},
            7: {"tempC": 30.0, "rhPct": 30.0, "windKmh": 30.0, "index": 0.0},
            8: {"tempC": 25.0, "rhPct": 35.0, "windKmh": 20.0, "index": 1.0},
        }
        rows = make_hours(count=12, temp=12.0, rh=75.0, wind=5.0, index=4.0, overrides=overrides)
        res = drying.build_windows(rows)
        self.assertEqual(res["windows"][0]["start"], "2026-11-30T05:00")
        self.assertEqual(res["windows"][0]["end"], "2026-11-30T07:00")
        self.assertEqual(res["windows"][0]["score"], 100)
        self.assertEqual(res["windows"][0]["verdict"], "good")
        # Ensure none of the chosen windows overlap [5, 6, 7]
        for w in res["windows"][1:]:
            self.assertTrue(w["end"] < "2026-11-30T05:00" or w["start"] > "2026-11-30T07:00")

    def test_scans_at_most_48_hours(self) -> None:
        overrides = {
            i: {"tempC": 30.0, "rhPct": 30.0, "windKmh": 30.0, "index": 0.0}
            for i in range(48, 54)
        }
        rows = make_hours(count=60, temp=15.0, rh=70.0, wind=6.0, index=5.0, overrides=overrides)
        res = drying.build_windows(rows)
        self.assertEqual(res["hoursChecked"], 48)
        for w in res["windows"]:
            self.assertLess(w["start"], rows[48]["time"])
            self.assertLess(w["end"], rows[48]["time"])


if __name__ == "__main__":
    unittest.main()
