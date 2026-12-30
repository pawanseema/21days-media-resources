#!/usr/bin/env python3
"""Sahaja Atlas mapper + snapshot (fixture GeoJSON, no live Atlas)."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from api.centers import nearby_centers, reset_cache_for_tests, set_cache_for_tests
from api.centers_backend import BACKEND_SAHAJA_ATLAS, BACKEND_SYCENTERS, get_backend
from api.sahaja_atlas_backend import (
    SahajaAtlasBackend,
    event_to_detail,
    feature_to_row,
    reset_atlas_cache_for_tests,
    set_atlas_cache_for_tests,
)
from api.sahaja_atlas_client import fetch_all_event_features

PLEASANTON = {
    "type": "Feature",
    "id": 1204,
    "geometry": {"type": "Point", "coordinates": [-121.8747, 37.6624]},
    "properties": {
        "id": 1204,
        "title": "Pleasanton:East Bay",
        "eventType": "offline",
        "inactive": False,
        "address": {
            "city": "Pleasanton",
            "region": "California",
            "country": "United States",
            "street": "123 Main St",
            "venueName": "Library",
            "latitude": 37.6624,
            "longitude": -121.8747,
        },
        "schedule": {
            "firstDate": "2026-10-14T00:45:00+00:00",
            "firstDate_tz": "America/Los_Angeles",
            "weekdays": ["WE"],
        },
        "contactName": "Host",
        "contactEmail": "host@example.com",
        "contactPhone": "555-0100",
        "website": "https://example.com",
    },
}

ONLINE = {
    "type": "Feature",
    "id": 99,
    "geometry": {"type": "Point", "coordinates": [-121.87, 37.66]},
    "properties": {
        "id": 99,
        "title": "Zoom only",
        "eventType": "online",
        "address": {"latitude": 37.66, "longitude": -121.87, "city": "Pleasanton"},
        "schedule": {"weekdays": ["TH"]},
    },
}

PUNE = {
    "type": "Feature",
    "id": 7,
    "geometry": {"type": "Point", "coordinates": [73.85, 18.52]},
    "properties": {
        "id": 7,
        "title": "Pune:Sahakar Nagar",
        "eventType": "offline",
        "address": {
            "city": "Pune",
            "region": "Maharashtra",
            "country": "India",
            "latitude": 18.52,
            "longitude": 73.85,
        },
        "schedule": {"weekdays": ["SA", "SU"], "firstDate": "18:30"},
    },
}

NO_GEO = {
    "type": "Feature",
    "id": 8,
    "geometry": None,
    "properties": {
        "id": 8,
        "title": "No pin",
        "eventType": "offline",
        "address": {"city": "Nowhere"},
        "schedule": {"weekdays": ["MO"]},
    },
}


class SahajaAtlasMapperTests(unittest.TestCase):
    def test_feature_to_row_offline_point(self):
        row = feature_to_row(PLEASANTON)
        self.assertIsNotNone(row)
        self.assertEqual(row["id"], 1204)
        self.assertEqual(row["name"], "Pleasanton:East Bay")
        self.assertEqual(row["district"], "Pleasanton")
        self.assertAlmostEqual(row["lat"], 37.6624)
        self.assertAlmostEqual(row["lng"], -121.8747)
        self.assertEqual(row["time_day"], "WEDNESDAY")
        self.assertEqual(row["time_hour"], 1745)

    def test_skips_online_and_missing_geometry(self):
        self.assertIsNone(feature_to_row(ONLINE))
        self.assertIsNone(feature_to_row(NO_GEO))

    def test_multiple_weekdays_and_clock_time(self):
        row = feature_to_row(PUNE)
        self.assertEqual(row["time_day"], "SATURDAY, SUNDAY")
        self.assertEqual(row["time_hour"], 1830)

    def test_event_to_detail_maps_contacts(self):
        detail = event_to_detail(PLEASANTON["properties"] | {"id": 1204})
        self.assertEqual(detail["source"], "sahaja_atlas")
        self.assertEqual(detail["id"], 1204)
        self.assertEqual(detail["detail"].get("contact_1_name"), "Host")
        self.assertEqual(detail["detail"].get("website"), "https://example.com")


class SahajaAtlasCacheTests(unittest.TestCase):
    def setUp(self):
        reset_atlas_cache_for_tests()
        reset_cache_for_tests()

    def tearDown(self):
        reset_atlas_cache_for_tests()
        reset_cache_for_tests()

    def test_pages_until_complete(self):
        pages = [
            {
                "type": "FeatureCollection",
                "features": [PLEASANTON],
                "hasNextPage": True,
                "nextPage": 2,
            },
            {
                "type": "FeatureCollection",
                "features": [PUNE, ONLINE, NO_GEO],
                "hasNextPage": False,
            },
        ]

        def _page(*, page=1, limit=2000):
            return pages[page - 1]

        with patch("api.sahaja_atlas_client.fetch_events_geojson_page", side_effect=_page):
            features = fetch_all_event_features()
        self.assertEqual(len(features), 4)

        with patch(
            "api.sahaja_atlas_backend.fetch_all_event_features",
            return_value=features,
        ):
            rows = SahajaAtlasBackend().list_rows()
        ids = {row["id"] for row in rows}
        self.assertEqual(ids, {1204, 7})

    def test_nearby_uses_atlas_snapshot_when_source_set(self):
        set_atlas_cache_for_tests(
            [
                feature_to_row(PLEASANTON),
                feature_to_row(PUNE),
            ]
        )
        payload = nearby_centers(37.6624, -121.8747, radius_km=20, source="sahaja_atlas")
        self.assertEqual(payload["query"]["source"], BACKEND_SAHAJA_ATLAS)
        ids = [r["id"] for r in payload["results"]]
        self.assertEqual(ids, [1204])

    def test_default_backend_stays_sycenters(self):
        os.environ.pop("CENTERS_BACKEND", None)
        set_cache_for_tests(
            [
                {
                    "id": 3512,
                    "name": "SY Pleasanton",
                    "lat": 37.6624,
                    "lng": -121.8747,
                }
            ]
        )
        self.assertEqual(get_backend().name, BACKEND_SYCENTERS)
        payload = nearby_centers(37.6624, -121.8747, radius_km=20)
        self.assertEqual(payload["query"]["source"], "sycenters")
        self.assertEqual(payload["results"][0]["id"], 3512)


if __name__ == "__main__":
    unittest.main()
