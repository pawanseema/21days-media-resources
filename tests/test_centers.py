#!/usr/bin/env python3
"""Unit tests for SY Centers nearby/search helpers (fixture cache, no live SY)."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from unittest.mock import patch  # noqa: E402

from api.centers import (  # noqa: E402
    get_center_detail,
    haversine_km,
    nearby_centers,
    normalize_list_card,
    reset_cache_for_tests,
    search_centers,
    set_cache_for_tests,
)

FIXTURE = [
    {
        "id": 1,
        "name": "Pune:Sahakar Nagar",
        "country": "India",
        "state": "Maharashtra",
        "district": "Pune",
        "time_day": "SATURDAY",
        "time_hour": 1830,
        "lat": 18.48915,
        "lng": 73.77955,
    },
    {
        "id": 2,
        "name": "Pune:Kothrud",
        "country": "India",
        "state": "Maharashtra",
        "district": "Pune",
        "time_day": "SUNDAY",
        "time_hour": 1000,
        "lat": 18.5074,
        "lng": 73.8077,
    },
    {
        "id": 3,
        "name": "San Jose:South",
        "country": "United States",
        "state": "California",
        "district": "San Jose",
        "time_day": "WEDNESDAY",
        "time_hour": 1900,
        "lat": 37.3382,
        "lng": -121.8863,
    },
    {
        "id": 4,
        "name": "Oakland:North",
        "country": "United States",
        "state": "California",
        "district": "Oakland",
        "time_day": "FRIDAY",
        "time_hour": 1930,
        "lat": 37.8044,
        "lng": -122.2712,
    },
]


class CentersHelpersTests(unittest.TestCase):
    def setUp(self):
        reset_cache_for_tests()
        set_cache_for_tests(FIXTURE)

    def tearDown(self):
        reset_cache_for_tests()

    def test_haversine_same_point_is_zero(self):
        self.assertAlmostEqual(haversine_km(18.5, 73.8, 18.5, 73.8), 0.0, places=6)

    def test_normalize_list_card(self):
        card = normalize_list_card(FIXTURE[0], distance_km=12.345)
        self.assertEqual(card["id"], 1)
        self.assertEqual(card["timeDay"], "SATURDAY")
        self.assertEqual(card["timeHour"], 1830)
        self.assertEqual(card["distanceKm"], 12.35)

    def test_nearby_orders_by_distance_and_respects_radius(self):
        # Near San Jose South
        payload = nearby_centers(37.34, -121.89, radius_km=20, limit=10)
        ids = [r["id"] for r in payload["results"]]
        self.assertIn(3, ids)
        self.assertNotIn(1, ids)
        self.assertEqual(ids[0], 3)
        self.assertIn("distanceKm", payload["results"][0])
        self.assertEqual(payload["query"]["radiusKm"], 20)
        self.assertEqual(payload["query"]["source"], "sycenters")

    def test_nearby_excludes_outside_radius(self):
        payload = nearby_centers(37.34, -121.89, radius_km=5, limit=10)
        ids = [r["id"] for r in payload["results"]]
        self.assertEqual(ids, [3])

    @patch("api.geocode.geocode_city")
    def test_search_city_geocodes_then_nearby(self, mock_geocode):
        from api.geocode import GeocodedPlace

        mock_geocode.return_value = GeocodedPlace(
            lat=18.52,
            lng=73.85,
            display_name="Pune, Maharashtra, India",
        )
        payload = search_centers("Pune", radius_km=50)
        ids = [r["id"] for r in payload["results"]]
        self.assertEqual(set(ids), {1, 2})
        self.assertTrue(all("distanceKm" in r for r in payload["results"]))
        self.assertEqual(payload["query"]["geocodeStatus"], "ok")
        self.assertIn("resolvedLat", payload["query"])
        mock_geocode.assert_called_once()

    @patch("api.geocode.geocode_city")
    def test_search_tracy_finds_nearby_california_centers(self, mock_geocode):
        from api.geocode import GeocodedPlace

        # Tracy, CA — no fixture center is named Tracy.
        mock_geocode.return_value = GeocodedPlace(
            lat=37.73855,
            lng=-121.42014,
            display_name="Tracy, San Joaquin County, California, United States",
        )
        payload = search_centers("Tracy", radius_km=250 * 1.60934)
        ids = [r["id"] for r in payload["results"]]
        self.assertIn(3, ids)  # San Jose
        self.assertIn(4, ids)  # Oakland
        self.assertNotIn(1, ids)  # Pune
        self.assertEqual(payload["query"]["geocodeStatus"], "ok")

    @patch("api.geocode.geocode_city")
    def test_search_no_match(self, mock_geocode):
        mock_geocode.return_value = None
        payload = search_centers("Atlantis", radius_km=50)
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["results"], [])
        self.assertEqual(payload["query"]["geocodeStatus"], "not_found")

    def test_search_requires_query(self):
        with self.assertRaises(ValueError):
            search_centers("  ")

    def test_get_center_detail_unwraps_nested_center(self):
        wrapped = {
            "success": True,
            "center": {
                "id": 3513,
                "name": "Sunnyvale:South Bay",
                "country": "United_States",
                "state": "California",
                "district": "Santa_Clara_County",
                "lat": 37.36279,
                "lng": -122.00558,
                "time_day": "THURSDAY",
                "time_hour": 1930,
                "address": "Ponderosa Park Building",
            },
        }
        with patch("api.sycenters_backend.fetch_center", return_value=wrapped):
            detail = get_center_detail(3513)
        self.assertEqual(detail["id"], 3513)
        self.assertEqual(detail["name"], "Sunnyvale:South Bay")
        self.assertEqual(detail["timeDay"], "THURSDAY")
        self.assertEqual(detail["source"], "sycenters")
        self.assertEqual(detail["detail"].get("address"), "Ponderosa Park Building")


if __name__ == "__main__":
    unittest.main()
