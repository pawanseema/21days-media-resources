"""Unit tests for year playlist → session slicing."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from api.year_recordings import resolve_year_recordings


def _item(video_id, title, hours_ago, channel="UCx"):
    published = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    return {
        "contentDetails": {"videoId": video_id, "videoPublishedAt": published},
        "snippet": {
            "title": title,
            "channelId": channel,
            "thumbnails": {},
            "publishedAt": published,
        },
    }


class FakePlaylistItems:
    def __init__(self, items):
        self._items = items

    def list(self, **kwargs):
        parent = self

        class Req:
            def execute(self_inner):
                return {"items": parent._items}

        return Req()


class FakeVideos:
    def __init__(self, live_by_id=None, live_details_by_id=None):
        # video_id -> liveBroadcastContent (default "none" = past / VOD)
        self._live_by_id = live_by_id or {}
        self._live_details_by_id = live_details_by_id or {}

    def list(self, **kwargs):
        parent = self
        ids = [i for i in (kwargs.get("id") or "").split(",") if i]

        class Req:
            def execute(self_inner):
                items = []
                for vid in ids:
                    live_bc = parent._live_by_id.get(vid, "none")
                    item = {
                        "id": vid,
                        "snippet": {
                            "title": vid,
                            "liveBroadcastContent": live_bc,
                        },
                    }
                    details = parent._live_details_by_id.get(vid)
                    if details:
                        item["liveStreamingDetails"] = details
                    elif live_bc == "upcoming":
                        item["liveStreamingDetails"] = {
                            "scheduledStartTime": "2099-01-01T00:00:00Z",
                        }
                    elif live_bc == "none" and vid.startswith("live_done"):
                        item["liveStreamingDetails"] = {
                            "actualStartTime": "2026-01-01T00:00:00Z",
                            "actualEndTime": "2026-01-01T01:00:00Z",
                        }
                    items.append(item)
                return {"items": items}

        return Req()


class FakeYouTube:
    def __init__(self, items, live_by_id=None, live_details_by_id=None):
        self._items = items
        self._live_by_id = live_by_id or {}
        self._live_details_by_id = live_details_by_id or {}

    def playlistItems(self):
        return FakePlaylistItems(self._items)

    def videos(self):
        return FakeVideos(self._live_by_id, self._live_details_by_id)


class YearRecordingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        )
        json.dump(
            {
                "years": [
                    {
                        "year": 2027,
                        "title": "21 Days 2027",
                        "playlist_id": "",
                        "sessions": [
                            {
                                "id": "2027-s1",
                                "label": "Session 1",
                                "video_count": 21,
                                "start_date": "2027-01-19",
                                "end_date": "2027-03-30",
                            }
                        ],
                    },
                    {
                        "year": 2026,
                        "title": "21 Days 2026",
                        "playlist_id": "PLtest",
                        "sessions": [
                            {
                                "id": "s1",
                                "label": "Session 1",
                                "video_count": 2,
                                "start_date": "2026-01-05",
                                "end_date": "2026-01-25",
                            },
                            {
                                "id": "s2a",
                                "label": "Session 2A",
                                "video_count": 1,
                                "start_date": "2026-02-01",
                                "end_date": "2026-02-11",
                            },
                            {
                                "id": "s2b",
                                "label": "Session 2B",
                                "video_count": 1,
                                "start_date": "2026-02-12",
                                "end_date": "2026-02-21",
                            },
                        ],
                    }
                ]
            },
            self.tmp,
        )
        self.tmp.close()
        self.config_path = Path(self.tmp.name)

    def test_slices_oldest_first_by_session_counts(self):
        # hours_ago: larger = older. Playlist is sliced oldest→newest into sessions,
        # then sessions are returned newest-first for the Recordings UI.
        items = [
            _item("new", "Newest", 1),
            _item("old", "Oldest", 40),
            _item("mid", "Middle", 20),
            _item("mid2", "Middle2", 10),
        ]
        payload = resolve_year_recordings(
            config_path=self.config_path,
            youtube_client=FakeYouTube(items),
            use_cache=False,
            year=2026,
        )
        self.assertEqual(payload["year"], 2026)
        self.assertEqual(
            [s["id"] for s in payload["sessions"]],
            ["s2b", "s2a", "s1"],
        )
        self.assertEqual(
            [v["video_id"] for v in payload["sessions"][0]["videos"]],
            ["new"],
        )
        self.assertEqual(
            [v["video_id"] for v in payload["sessions"][1]["videos"]],
            ["mid2"],
        )
        self.assertEqual(
            [v["video_id"] for v in payload["sessions"][2]["videos"]],
            ["old", "mid"],
        )
        self.assertEqual(payload["sessions"][0]["starts_at"], "2026-02-12")
        self.assertEqual(payload["sessions"][0]["ends_at"], "2026-02-21")
        self.assertEqual(payload["sessions"][2]["starts_at"], "2026-01-05")
        self.assertEqual(payload["sessions"][2]["ends_at"], "2026-01-25")

    def test_short_playlist_does_not_invent_videos(self):
        items = [_item("only", "Only", 5)]
        payload = resolve_year_recordings(
            config_path=self.config_path,
            youtube_client=FakeYouTube(items),
            use_cache=False,
            year=2026,
        )
        by_id = {s["id"]: s for s in payload["sessions"]}
        self.assertEqual(len(by_id["s1"]["videos"]), 1)
        self.assertEqual(by_id["s2a"]["videos"], [])
        self.assertEqual(by_id["s2b"]["videos"], [])
        # Dates come from config even when a session has no videos yet.
        self.assertEqual(by_id["s2a"]["starts_at"], "2026-02-01")
        self.assertEqual(by_id["s2a"]["ends_at"], "2026-02-11")
        # Newest session first in the returned list.
        self.assertEqual(payload["sessions"][0]["id"], "s2b")

    def test_omits_upcoming_and_live_playlist_videos(self):
        items = [
            _item("old", "Oldest past", 40),
            _item("mid", "Middle past", 20),
            _item("sched", "Scheduled future", 1),
            _item("live_now", "Currently live", 2),
        ]
        payload = resolve_year_recordings(
            config_path=self.config_path,
            youtube_client=FakeYouTube(
                items,
                live_by_id={
                    "sched": "upcoming",
                    "live_now": "live",
                },
            ),
            use_cache=False,
            year=2026,
        )
        all_ids = [
            v["video_id"]
            for s in payload["sessions"]
            for v in s["videos"]
        ]
        self.assertEqual(all_ids, ["old", "mid"])
        self.assertNotIn("sched", all_ids)
        self.assertNotIn("live_now", all_ids)

    def test_default_year_skips_empty_playlist_and_lists_years(self):
        payload = resolve_year_recordings(
            config_path=self.config_path,
            youtube_client=FakeYouTube([_item("old", "Oldest", 40)]),
            use_cache=False,
        )
        # 2027 is newest but has no playlist_id; omit-year clients get 2026.
        self.assertEqual(payload["year"], 2026)
        self.assertEqual(payload["playlist_id"], "PLtest")
        self.assertEqual(
            [y["year"] for y in payload["years"]],
            [2027, 2026],
        )
        self.assertTrue(
            any(v["video_id"] == "old" for s in payload["sessions"] for v in s["videos"])
        )

    def test_explicit_empty_year_still_returns_shell(self):
        payload = resolve_year_recordings(
            config_path=self.config_path,
            youtube_client=FakeYouTube([]),
            use_cache=False,
            year=2027,
        )
        self.assertEqual(payload["year"], 2027)
        self.assertEqual(payload["playlist_id"], "")
        self.assertEqual(payload["sessions"][0]["id"], "2027-s1")
        self.assertEqual(payload["sessions"][0]["starts_at"], "2027-01-19")
        self.assertEqual(payload["sessions"][0]["ends_at"], "2027-03-30")
        self.assertEqual(payload["sessions"][0]["videos"], [])

    def test_empty_playlist_does_not_call_youtube(self):
        class ExplodingYouTube:
            def playlistItems(self):
                raise AssertionError("empty playlist_id should skip YouTube")

            def videos(self):
                raise AssertionError("empty playlist_id should skip YouTube")

        payload = resolve_year_recordings(
            config_path=self.config_path,
            youtube_client=ExplodingYouTube(),
            use_cache=False,
            year=2027,
        )
        self.assertEqual(payload["year"], 2027)
        self.assertEqual(payload["sessions"][0]["videos"], [])

    def test_uses_scheduled_go_live_not_youtube_publish(self):
        items = [
            _item("day1", "Day 1", 1),
            _item("day2", "Day 2", 2),
        ]
        payload = resolve_year_recordings(
            config_path=self.config_path,
            youtube_client=FakeYouTube(
                items,
                live_details_by_id={
                    "day1": {
                        "scheduledStartTime": "2026-01-24T14:30:00Z",
                        "actualStartTime": "2026-01-24T14:32:00Z",
                    },
                    "day2": {
                        "scheduledStartTime": "2026-01-25T14:30:00Z",
                        "actualStartTime": "2026-01-25T14:31:00Z",
                    },
                },
            ),
            use_cache=False,
            year=2026,
        )
        by_id = {
            v["video_id"]: v
            for s in payload["sessions"]
            for v in s["videos"]
        }
        self.assertTrue(by_id["day1"]["published_at"].startswith("2026-01-24T14:30:00"))
        self.assertTrue(by_id["day2"]["published_at"].startswith("2026-01-25T14:30:00"))
        # Oldest scheduled first inside Session 1 (video_count 2).
        self.assertEqual(
            [v["video_id"] for v in payload["sessions"][2]["videos"]],
            ["day1", "day2"],
        )

    def test_unknown_year_raises(self):
        with self.assertRaises(ValueError):
            resolve_year_recordings(
                config_path=self.config_path,
                youtube_client=FakeYouTube([]),
                use_cache=False,
                year=2019,
            )


if __name__ == "__main__":
    unittest.main()
