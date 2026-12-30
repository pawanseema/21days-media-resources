"""Unit tests for GET /api/notices time windows."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from api.notices import list_active_notices


class NoticesTests(unittest.TestCase):
    def _write(self, payload):
        tmp = tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        )
        json.dump(payload, tmp)
        tmp.close()
        self.addCleanup(lambda: Path(tmp.name).unlink(missing_ok=True))
        return Path(tmp.name)

    def test_includes_notice_inside_window(self):
        path = self._write(
            {
                "notices": [
                    {
                        "id": "2027-s1-start",
                        "title": "New session starting soon",
                        "body": "Session 1 begins January 19.",
                        "starts_at": "2026-12-30",
                        "ends_at": "2027-03-30",
                        "cta": "live",
                        "cta_label": "Open Upcoming",
                    }
                ]
            }
        )
        payload = list_active_notices(path=path, today=date(2026, 12, 30))
        self.assertEqual(len(payload["notices"]), 1)
        notice = payload["notices"][0]
        self.assertEqual(notice["id"], "2027-s1-start")
        self.assertEqual(notice["cta"], "live")
        self.assertEqual(notice["cta_label"], "Open Upcoming")
        self.assertNotIn("starts_at", notice)

    def test_hides_before_start_and_after_end(self):
        path = self._write(
            {
                "notices": [
                    {
                        "id": "s1",
                        "title": "Soon",
                        "body": "Body",
                        "starts_at": "2027-01-19",
                        "ends_at": "2027-03-30",
                    }
                ]
            }
        )
        self.assertEqual(
            list_active_notices(path=path, today=date(2027, 1, 18))["notices"],
            [],
        )
        self.assertEqual(
            len(list_active_notices(path=path, today=date(2027, 3, 30))["notices"]),
            1,
        )
        self.assertEqual(
            list_active_notices(path=path, today=date(2027, 3, 31))["notices"],
            [],
        )

    def test_seeded_jan19_notice_is_active_today(self):
        payload = list_active_notices(today=date(2026, 12, 30))
        ids = [n["id"] for n in payload["notices"]]
        self.assertIn("2027-s1-start", ids)

    def test_drops_unknown_cta(self):
        path = self._write(
            {
                "notices": [
                    {
                        "id": "x",
                        "title": "Hi",
                        "body": "There",
                        "cta": "admin",
                    }
                ]
            }
        )
        notice = list_active_notices(path=path, today=date(2026, 12, 30))["notices"][0]
        self.assertNotIn("cta", notice)


if __name__ == "__main__":
    unittest.main()
