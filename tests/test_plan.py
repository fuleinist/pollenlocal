"""Offline unit tests for the pure 48-hour hay fever action plan module."""

from __future__ import annotations

import re
import unittest
from datetime import datetime, timedelta
from typing import Any

from pollenlocal import model
from pollenlocal.plan import build_plan

REQUIRED_ITEM_KEYS = {"key", "time", "endTime", "title", "detail", "source"}
EXPECTED_KEYS = {"medicine", "ventilation", "outdoor", "cleanup"}
ALLOWED_SOURCES = {"ASCIA hay fever guidance", "pollenlocal model"}


def make_hours(
    start: str = "2026-11-30T00:00",
    count: int = 48,
    index: float = 2.0,
    precip: float = 0.0,
    rh: float = 55.0,
    wind: float = 12.0,
    overrides: dict[int, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Generate deterministic hourly rows starting at local timestamp `start`."""
    base = datetime.strptime(start, "%Y-%m-%dT%H:%M")
    rows: list[dict[str, Any]] = []
    for i in range(count):
        ts = (base + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M")
        row: dict[str, Any] = {
            "time": ts,
            "index": float(index),
            "level": model.level_label(index),
            "precipMm": float(precip),
            "rhPct": float(rh),
            "windKmh": float(wind),
        }
        if overrides and i in overrides:
            row.update(overrides[i])
            row["level"] = model.level_label(float(row["index"]))
        rows.append(row)
    return rows


def by_key(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["key"]: item for item in plan["items"]}


class TestPlan(unittest.TestCase):
    def test_four_items_and_required_keys(self) -> None:
        plan = build_plan(make_hours(index=4.5))
        self.assertEqual(set(plan.keys()), {"generatedFor", "hoursScanned", "items", "note"})
        self.assertEqual(len(plan["items"]), 4)
        self.assertEqual({item["key"] for item in plan["items"]}, EXPECTED_KEYS)
        for item in plan["items"]:
            self.assertEqual(set(item.keys()), REQUIRED_ITEM_KEYS)

    def test_items_sorted_by_time_ascending(self) -> None:
        overrides = {
            3: {"index": 1.0},
            4: {"index": 1.2},
            9: {"index": 2.5},
            10: {"index": 2.5},
            15: {"index": 7.5},
        }
        plan = build_plan(make_hours(index=5.0, overrides=overrides))
        times = [item["time"] for item in plan["items"]]
        self.assertEqual(times, sorted(times))

    def test_high_all_day_case(self) -> None:
        plan = build_plan(make_hours(index=7.8, rh=40.0, precip=0.0))
        items = by_key(plan)
        self.assertEqual(items["ventilation"]["title"], "Keep windows closed")
        self.assertIsNone(items["ventilation"]["endTime"])
        self.assertEqual(items["outdoor"]["title"], "Move exercise indoors")
        self.assertIn("Train indoors.", items["outdoor"]["detail"])

    def test_low_day_case(self) -> None:
        overrides = {
            2: {"index": 0.6},
            3: {"index": 0.8},
            8: {"index": 1.1},
            9: {"index": 1.2},
        }
        plan = build_plan(make_hours(index=2.2, overrides=overrides))
        items = by_key(plan)
        self.assertEqual(items["ventilation"]["title"], "Open windows to air the house")
        self.assertEqual(items["ventilation"]["time"], "2026-11-30T02:00")
        self.assertEqual(items["ventilation"]["endTime"], "2026-11-30T04:00")
        self.assertEqual(items["outdoor"]["title"], "Best outdoor window")
        out_hour = int(items["outdoor"]["time"][11:13])
        self.assertGreaterEqual(out_hour, 7)
        self.assertLess(out_hour, 19)
        self.assertEqual(items["outdoor"]["time"], "2026-11-30T08:00")
        self.assertEqual(items["outdoor"]["endTime"], "2026-11-30T10:00")

    def test_rain_washout_blocks_ventilation_block(self) -> None:
        overrides = {
            2: {"index": 0.4, "precipMm": 0.8},
            3: {"index": 0.5, "precipMm": 0.0},
            5: {"index": 1.5, "precipMm": 0.0},
            6: {"index": 1.5, "precipMm": 0.0},
        }
        plan = build_plan(make_hours(index=5.5, overrides=overrides))
        vent = by_key(plan)["ventilation"]
        self.assertEqual(vent["title"], "Open windows to air the house")
        self.assertEqual(vent["time"], "2026-11-30T05:00")
        self.assertEqual(vent["endTime"], "2026-11-30T07:00")

    def test_ventilation_brief_one_hour_fallback(self) -> None:
        overrides = {
            4: {"index": 3.5, "precipMm": 0.0, "rhPct": 85.0},
            6: {"index": 3.2, "precipMm": 0.0, "rhPct": 60.0},
        }
        plan = build_plan(make_hours(index=5.5, overrides=overrides))
        vent = by_key(plan)["ventilation"]
        self.assertEqual(vent["title"], "Air the house briefly")
        self.assertEqual(vent["time"], "2026-11-30T04:00")
        self.assertEqual(vent["endTime"], "2026-11-30T05:00")

    def test_morning_peak_medicine_time(self) -> None:
        overrides = {9: {"index": 6.4}}
        plan = build_plan(make_hours(start="2026-11-30T00:00", index=2.0, overrides=overrides))
        med = by_key(plan)["medicine"]
        self.assertEqual(med["title"], "Take your hay fever medicine")
        self.assertEqual(med["time"], "2026-11-30T07:00")
        self.assertIsNone(med["endTime"])
        self.assertIn("09:00", med["detail"])

    def test_peak_near_now_clamps_medicine_time(self) -> None:
        overrides = {1: {"index": 7.0}}
        plan = build_plan(make_hours(start="2026-11-30T08:00", index=2.0, overrides=overrides))
        med = by_key(plan)["medicine"]
        self.assertEqual(med["time"], "2026-11-30T08:00")

        overrides0 = {0: {"index": 8.0}}
        plan0 = build_plan(make_hours(start="2026-11-30T08:00", index=2.0, overrides=overrides0))
        self.assertEqual(by_key(plan0)["medicine"]["time"], "2026-11-30T08:00")

    def test_48_hour_boundary_no_time_outside_window(self) -> None:
        for start in ("2026-11-30T00:00", "2026-11-30T11:00", "2026-11-30T19:00", "2026-11-30T22:00"):
            for idx in (1.5, 7.5):
                rows = make_hours(start=start, count=48, index=idx)
                plan = build_plan(rows)
                first_t = rows[0]["time"]
                last_t = rows[-1]["time"]
                for item in plan["items"]:
                    self.assertGreaterEqual(item["time"], first_t)
                    self.assertLessEqual(item["time"], last_t)

    def test_low_peak_gives_no_medicine_reminder(self) -> None:
        plan = build_plan(make_hours(index=2.4))
        med = by_key(plan)["medicine"]
        self.assertEqual(med["title"], "No medicine reminder needed today")
        self.assertEqual(med["source"], "ASCIA hay fever guidance")

    def test_cleanup_uses_outdoor_end_on_low_day_and_2000_on_high_day(self) -> None:
        low_plan = build_plan(make_hours(index=2.0, overrides={10: {"index": 0.5}, 11: {"index": 0.5}}))
        low_items = by_key(low_plan)
        self.assertEqual(low_items["cleanup"]["time"], low_items["outdoor"]["endTime"])
        self.assertEqual(low_items["cleanup"]["title"], "Shower and change after outdoor time")
        self.assertIsNone(low_items["cleanup"]["endTime"])

        high_plan = build_plan(make_hours(index=7.2))
        high_items = by_key(high_plan)
        self.assertEqual(high_items["cleanup"]["time"], "2026-11-30T20:00")
        self.assertEqual(high_items["cleanup"]["title"], "Shower before bed")
        self.assertIsNone(high_items["cleanup"]["endTime"])

    def test_end_time_always_after_time(self) -> None:
        scenarios = [
            make_hours(index=1.5),
            make_hours(index=5.5, overrides={4: {"index": 3.5}}),
            make_hours(index=7.5),
        ]
        for rows in scenarios:
            plan = build_plan(rows)
            for item in plan["items"]:
                if item["endTime"] is not None:
                    self.assertGreater(item["endTime"], item["time"])

    def test_fewer_than_two_rows_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            build_plan([])
        with self.assertRaises(ValueError):
            build_plan(make_hours(count=1))

    def test_detail_sentence_word_limit(self) -> None:
        scenarios = [
            make_hours(index=1.5),
            make_hours(index=5.5, overrides={4: {"index": 3.5}}),
            make_hours(index=7.5),
        ]
        for rows in scenarios:
            plan = build_plan(rows)
            for item in plan["items"]:
                self.assertLessEqual(len(item["title"].split()), 6)
                sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", item["detail"]) if s.strip()]
                for sentence in sentences:
                    self.assertLessEqual(len(sentence.split()), 25, msg=sentence)

    def test_no_empty_title_detail_or_source(self) -> None:
        for idx in (1.0, 4.0, 8.0):
            plan = build_plan(make_hours(index=idx))
            for item in plan["items"]:
                self.assertTrue(item["title"].strip())
                self.assertTrue(item["detail"].strip())
                self.assertIn(item["source"], ALLOWED_SOURCES)

    def test_generated_for_and_hours_scanned(self) -> None:
        plan_48 = build_plan(make_hours(start="2026-12-01T06:00", count=48))
        self.assertEqual(plan_48["generatedFor"], "2026-12-01")
        self.assertEqual(plan_48["hoursScanned"], 48)

        plan_10 = build_plan(make_hours(start="2026-12-02T09:00", count=10))
        self.assertEqual(plan_10["generatedFor"], "2026-12-02")
        self.assertEqual(plan_10["hoursScanned"], 10)

        plan_60 = build_plan(make_hours(start="2026-12-03T05:00", count=60))
        self.assertEqual(plan_60["hoursScanned"], 48)

    def test_outdoor_fallback_to_next_day_daylight_then_h24(self) -> None:
        # Evening start: no daylight block today, so falls back to daylight in hours[24:48]
        rows = make_hours(start="2026-11-30T20:00", count=48, index=3.5)
        plan = build_plan(rows)
        outdoor = by_key(plan)["outdoor"]
        self.assertEqual(outdoor["time"][:10], "2026-12-02")
        self.assertGreaterEqual(int(outdoor["time"][11:13]), 7)
        self.assertLess(int(outdoor["time"][11:13]), 19)

        # Short night-only slice: no daylight in today or hours[24:48], falls back to H24
        night_rows = make_hours(start="2026-11-30T21:00", count=4, index=2.0)
        night_plan = build_plan(night_rows)
        self.assertEqual(by_key(night_plan)["outdoor"]["time"], "2026-11-30T21:00")


if __name__ == "__main__":
    unittest.main()
