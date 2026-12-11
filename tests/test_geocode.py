#!/usr/bin/env python3
"""Unit tests for city geocoding helpers (no live Nominatim)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from api.geocode import (  # noqa: E402
    GeocodedPlace,
    expand_us_state_abbreviations,
    geocode_city,
    reset_geocode_cache_for_tests,
    select_place,
)


class GeocodeHelpersTests(unittest.TestCase):
    def setUp(self):
        reset_geocode_cache_for_tests()

    def tearDown(self):
        reset_geocode_cache_for_tests()

    def test_expand_tracy_ca_to_california(self):
        self.assertEqual(
            expand_us_state_abbreviations("Tracy, CA"),
            "Tracy, California",
        )
        self.assertEqual(
            expand_us_state_abbreviations("Tracy, CA, USA"),
            "Tracy, California, USA",
        )
        self.assertEqual(expand_us_state_abbreviations("Tracy"), "Tracy")

    def test_does_not_expand_in_as_indiana(self):
        self.assertEqual(expand_us_state_abbreviations("Pune, IN"), "Pune, IN")

    def test_select_place_prefers_closest_to_bias(self):
        tracy_ca = GeocodedPlace(37.73855, -121.42014, "Tracy, California")
        tracy_mn = GeocodedPlace(44.23329, -95.61918, "Tracy, Minnesota")
        # Pleasanton
        chosen = select_place(
            [tracy_mn, tracy_ca],
            bias_lat=37.6624,
            bias_lng=-121.8747,
        )
        self.assertEqual(chosen, tracy_ca)

    def test_select_place_without_bias_keeps_first(self):
        first = GeocodedPlace(1.0, 2.0, "First")
        second = GeocodedPlace(3.0, 4.0, "Second")
        self.assertEqual(select_place([first, second]), first)

    @patch("api.geocode._fetch_nominatim")
    def test_geocode_city_uses_expanded_query(self, mock_fetch):
        mock_fetch.return_value = [
            GeocodedPlace(
                37.73855,
                -121.42014,
                "Tracy, San Joaquin County, California, United States",
                country_code="us",
                state="California",
            )
        ]
        place = geocode_city("Tracy, CA")
        self.assertIsNotNone(place)
        self.assertAlmostEqual(place.lat, 37.73855, places=4)
        mock_fetch.assert_called_once_with("Tracy, California")


if __name__ == "__main__":
    unittest.main()
