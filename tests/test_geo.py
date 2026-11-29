"""Offline unit tests for pollenlocal.geo."""

from __future__ import annotations

import math
import unittest

from pollenlocal.geo import (
    bbox_around,
    bearing_deg,
    compass_label,
    haversine_km,
    validate_coords,
)


class TestGeo(unittest.TestCase):
    def test_validate_coords_valid(self) -> None:
        lat, lon = validate_coords("-37.91482", "144.75089")
        self.assertAlmostEqual(lat, -37.91482, places=5)
        self.assertAlmostEqual(lon, 144.75089, places=5)

    def test_validate_coords_rejects_bad_inputs(self) -> None:
        for lat, lon in [
            ("abc", 144.0),
            (-37.9, "xyz"),
            (91.0, 144.0),
            (-91.0, 144.0),
            (-37.9, 181.0),
            (-37.9, -181.0),
            (math.nan, 144.0),
            (-37.9, math.inf),
        ]:
            with self.assertRaises(ValueError):
                validate_coords(lat, lon)  # type: ignore[arg-type]

    def test_haversine_distance(self) -> None:
        self.assertAlmostEqual(haversine_km(-37.9, 144.7, -37.9, 144.7), 0.0, places=6)
        # Melbourne CBD (-37.8136, 144.9631) to Point Cook (-37.91482, 144.75089) ~ 21.7 km
        dist = haversine_km(-37.8136, 144.9631, -37.91482, 144.75089)
        self.assertGreater(dist, 20.0)
        self.assertLess(dist, 24.0)
        # Symmetry
        rev = haversine_km(-37.91482, 144.75089, -37.8136, 144.9631)
        self.assertAlmostEqual(dist, rev, places=6)

    def test_bearing_and_compass(self) -> None:
        self.assertAlmostEqual(bearing_deg(-38.0, 145.0, -37.0, 145.0), 0.0, places=1)
        self.assertAlmostEqual(bearing_deg(-38.0, 145.0, -39.0, 145.0), 180.0, places=1)
        self.assertEqual(compass_label(0.0), "N")
        self.assertEqual(compass_label(45.0), "NE")
        self.assertEqual(compass_label(90.0), "E")
        self.assertEqual(compass_label(180.0), "S")
        self.assertEqual(compass_label(270.0), "W")
        self.assertEqual(compass_label(355.0), "N")

    def test_bbox_around(self) -> None:
        south, west, north, east = bbox_around(-37.91482, 144.75089, 2.0)
        self.assertLess(south, -37.91482)
        self.assertGreater(north, -37.91482)
        self.assertLess(west, 144.75089)
        self.assertGreater(east, 144.75089)


if __name__ == "__main__":
    unittest.main()
