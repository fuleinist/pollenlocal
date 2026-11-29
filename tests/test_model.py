"""Offline unit tests for pollenlocal.model."""

from __future__ import annotations

import math
import unittest

from pollenlocal.model import (
    anchor_index,
    build_drivers,
    build_reason,
    confidence_band,
    confidence_half_width,
    confidence_label,
    emission_potential,
    grainToIndex,
    grain_to_index,
    level_label,
    mixing_factor,
    model_index,
    summarize_days,
)


class TestModel(unittest.TestCase):
    def test_emission_potential_bounds_and_rain(self) -> None:
        self.assertEqual(emission_potential(10.0, 25.0, 0.0, 25.0), 0.0)
        self.assertAlmostEqual(emission_potential(30.0, 25.0, 0.0, 25.0), 100.0, places=4)
        self.assertAlmostEqual(emission_potential(30.0, 25.0, 2.5, 25.0), 50.0, places=4)
        self.assertEqual(emission_potential(30.0, 25.0, 5.0, 25.0), 0.0)

    def test_mixing_factor(self) -> None:
        self.assertAlmostEqual(mixing_factor(600.0), 1.0, places=4)
        self.assertAlmostEqual(mixing_factor(None), 1.0, places=4)
        self.assertAlmostEqual(mixing_factor(100.0), 2.0, places=4)
        self.assertAlmostEqual(mixing_factor(3000.0), 0.35, places=4)

    def test_model_index_neutral_vs_explicit_grass(self) -> None:
        idx_neutral = model_index(28.0, 35.0, 0.0, 20.0, 500.0, None)
        idx_explicit = model_index(28.0, 35.0, 0.0, 20.0, 500.0, 0.6)
        idx_high_grass = model_index(28.0, 35.0, 0.0, 20.0, 500.0, 1.0)
        self.assertAlmostEqual(idx_neutral, idx_explicit, places=6)
        self.assertGreater(idx_high_grass, idx_neutral)

    def test_model_index_calibration_table(self) -> None:
        cases = [
            ((28.0, 35.0, 0.0, 18.0, 900.0, 1.0), 7.8),
            ((13.0, 85.0, 0.0, 5.0, 300.0, 1.0), 1.7),
            ((34.0, 20.0, 0.0, 30.0, 2000.0, 1.0), 5.9),
            ((28.0, 35.0, 0.0, 18.0, 900.0, None), 4.7),
        ]
        for args, expected in cases:
            self.assertAlmostEqual(model_index(*args), expected, delta=0.1)

    def test_grain_to_index_boundaries(self) -> None:
        self.assertIs(grainToIndex, grain_to_index)
        cases = [
            (0.0, 0.0),
            (19.9, 3.9 * 19.9 / 20.0),
            (20.0, 3.9),
            (49.9, 3.9 + 3.0 * 29.9 / 30.0),
            (50.0, 6.9),
            (99.9, 6.9 + 2.0 * 49.9 / 50.0),
            (100.0, 8.9),
            (150.0, 8.9 + 1.1 * 50.0 / 100.0),
            (250.0, 10.0),
        ]
        for grains, expected in cases:
            self.assertAlmostEqual(grain_to_index(grains), expected, places=5)

    def test_level_labels_boundaries(self) -> None:
        expected = [
            (0.0, "low"),
            (2.95, "low"),
            (3.0, "moderate"),
            (5.95, "moderate"),
            (6.0, "high"),
            (7.95, "high"),
            (8.0, "very high"),
            (10.0, "very high"),
        ]
        for val, label in expected:
            self.assertEqual(level_label(val), label)

    def test_anchor_index_distance_and_expiry(self) -> None:
        idx, anchored, w = anchor_index(5.0, None, None, None)
        self.assertEqual((idx, anchored, w), (5.0, False, 0.0))

        # Older than 7 days -> unanchored
        idx_old, anchored_old, w_old = anchor_index(5.0, 100.0, 1.0, 7.1)
        self.assertEqual((idx_old, anchored_old, w_old), (5.0, False, 0.0))

        # Fresh trap 12 km away -> weight = exp(-1)
        idx_12, anchored_12, w_12 = anchor_index(4.0, 100.0, 12.0, 0.5)
        self.assertTrue(anchored_12)
        self.assertAlmostEqual(w_12, math.exp(-1.0), places=6)
        self.assertAlmostEqual(idx_12, w_12 * 8.9 + (1.0 - w_12) * 4.0, places=6)

    def test_confidence_half_width_and_band(self) -> None:
        hw_uncal = confidence_half_width(anchored=False, grass_available=False)
        self.assertAlmostEqual(hw_uncal, 3.0, places=4)
        self.assertEqual(confidence_label(hw_uncal), "wide")
        band = confidence_band(5.0, hw_uncal)
        self.assertGreaterEqual(band[1] - band[0], 2.0)

        hw_near = confidence_half_width(
            anchored=True, grass_available=True, distance_km=2.0, trap_age_days=0.2
        )
        self.assertAlmostEqual(hw_near, 0.7, places=4)
        self.assertEqual(confidence_label(hw_near), "narrow")

        hw_aging = confidence_half_width(
            anchored=True, grass_available=False, distance_km=10.0, trap_age_days=6.5
        )
        self.assertAlmostEqual(hw_aging, 3.2, places=4)

    def test_drivers_and_reason(self) -> None:
        drivers = build_drivers(28.0, 35.0, 0.0, 18.0, 450.0)
        self.assertGreaterEqual(len(drivers), 2)
        self.assertLessEqual(len(drivers), 4)
        weights = [d["weight"] for d in drivers]
        self.assertEqual(weights, sorted(weights, reverse=True))
        self.assertAlmostEqual(sum(weights), 1.0, places=2)

        rain_drivers = build_drivers(22.0, 80.0, 4.0, 12.0, 700.0)
        self.assertIn("rain", [d["key"] for d in rain_drivers])

        reason = build_reason(28.0, 35.0, 0.0, 18.0, 450.0)
        self.assertTrue(reason.endswith("."))
        self.assertLessEqual(len(reason.split()), 20)

    def test_summarize_days(self) -> None:
        rows = [
            {"time": f"2026-11-{day:02d}T{hr:02d}:00", "index": float(day - 20)}
            for day in range(21, 30)
            for hr in (0, 12)
        ]
        days = summarize_days(rows)
        self.assertEqual(len(days), 7)
        self.assertEqual(days[0]["date"], "2026-11-21")
        self.assertEqual(days[0]["max"], 1.0)
        self.assertEqual(days[0]["level"], "low")


if __name__ == "__main__":
    unittest.main()
