"""
Year playlist recordings for the 21Days mobile Recordings tab.

Config lists years with a YouTube playlist id and sessions (video counts
plus optional start_date / end_date calendar windows). Videos are sorted
oldest-first and sliced into those sessions; the API returns sessions
newest-first (by start_date).
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from api.live_sessions import (  # noqa: E402
    _call_with_network_retry,
    _get_youtube,
    _parse_yt_time,
    _thumbnail_from_snippet,
    _watch_url,
    youtube_io_lock,
)

# videos.list accepts at most 50 ids per request.
_VIDEOS_LIST_CHUNK = 50

DEFAULT_CONFIG_PATH = _PROJECT_ROOT / "config" / "year_playlists.json"
CACHE_TTL_SECONDS = 180

# Per-year payload cache (YouTube playlist fetch).
_cache: Dict[int, Dict[str, Any]] = {}


def _load_config(path: Optional[Path] = None) -> Dict[str, Any]:
    config_path = path or Path(
        os.environ.get("YEAR_PLAYLISTS_CONFIG", str(DEFAULT_CONFIG_PATH))
    )
    with config_path.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("year_playlists.json must be a JSON object")
    years = data.get("years")
    if not isinstance(years, list) or not years:
        raise ValueError("year_playlists.json must include a non-empty years array")
    return data


def _year_entries(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    years = [y for y in (config.get("years") or []) if isinstance(y, dict)]
    years.sort(key=lambda y: int(y.get("year") or 0), reverse=True)
    return years


def _years_index(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {
            "year": int(y.get("year") or 0),
            "title": (y.get("title") or "").strip() or str(int(y.get("year") or 0)),
        }
        for y in _year_entries(config)
        if int(y.get("year") or 0)
    ]


def _year_config(config: Dict[str, Any], year: Optional[int] = None) -> Dict[str, Any]:
    years = _year_entries(config)
    if not years:
        raise ValueError("year_playlists.json has no years")
    if year is None:
        # Old clients (no ?year=, no year tabs) must get a playlist with
        # videos. Skip upcoming seasons that have an empty playlist_id.
        for entry in years:
            if (entry.get("playlist_id") or "").strip():
                return entry
        return years[0]
    want = int(year)
    for entry in years:
        if int(entry.get("year") or 0) == want:
            return entry
    raise ValueError(f"Unknown recordings year {year}")


def _live_meta_by_id(youtube, video_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """
    videos.list for live status and livestream start times.

    playlistItems does not expose liveBroadcastContent or liveStreamingDetails.
    Finished livestreams report liveBroadcastContent=none; scheduled future
    sessions report upcoming.
    """
    meta: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(video_ids), _VIDEOS_LIST_CHUNK):
        chunk = video_ids[i : i + _VIDEOS_LIST_CHUNK]
        if not chunk:
            continue
        ids = ",".join(chunk)

        def _fetch(ids_csv: str = ids) -> Dict[str, Any]:
            return (
                youtube.videos()
                .list(part="snippet,liveStreamingDetails", id=ids_csv)
                .execute()
            )

        res = _call_with_network_retry(_fetch)
        for item in res.get("items") or []:
            video_id = (item.get("id") or "").strip()
            if not video_id:
                continue
            snippet = item.get("snippet") or {}
            live = item.get("liveStreamingDetails") or {}
            live_bc = (snippet.get("liveBroadcastContent") or "").strip().lower()
            meta[video_id] = {
                "past": live_bc not in {"upcoming", "live"},
                "scheduled_start": _parse_yt_time(live.get("scheduledStartTime")),
                "actual_start": _parse_yt_time(live.get("actualStartTime")),
            }
    return meta


def _keep_past_recordings(
    youtube, videos: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Drop upcoming/live items. Stamp published_at with scheduled go-live."""
    if not videos:
        return videos
    meta = _live_meta_by_id(youtube, [v["video_id"] for v in videos])
    past: List[Dict[str, Any]] = []
    skipped = 0
    for row in videos:
        info = meta.get(row["video_id"])
        if not info or not info.get("past"):
            skipped += 1
            continue
        scheduled = info.get("scheduled_start")
        actual = info.get("actual_start")
        if isinstance(scheduled, datetime):
            row = {**row, "published_at": scheduled}
        elif isinstance(actual, datetime):
            row = {**row, "published_at": actual}
        past.append(row)
    if skipped > 0:
        print(
            f"year_recordings: omitting {skipped} upcoming/live playlist "
            "video(s); Recordings tab is past-only",
            flush=True,
        )
    return past


def _list_playlist_videos(youtube, playlist_id: str) -> List[Dict[str, Any]]:
    videos: List[Dict[str, Any]] = []
    page_token = None
    while True:
        kwargs: Dict[str, Any] = {
            "part": "snippet,contentDetails",
            "playlistId": playlist_id,
            "maxResults": 50,
        }
        if page_token:
            kwargs["pageToken"] = page_token

        page_kwargs = dict(kwargs)

        def _fetch_page(k: Dict[str, Any] = page_kwargs) -> Dict[str, Any]:
            return youtube.playlistItems().list(**k).execute()

        res = _call_with_network_retry(_fetch_page)
        for item in res.get("items") or []:
            details = item.get("contentDetails") or {}
            snippet = item.get("snippet") or {}
            video_id = (details.get("videoId") or "").strip()
            if not video_id:
                continue
            title = (snippet.get("title") or "").strip()
            if title.lower() in {"deleted video", "private video"}:
                continue
            published = _parse_yt_time(
                details.get("videoPublishedAt") or snippet.get("publishedAt")
            )
            videos.append(
                {
                    "video_id": video_id,
                    "title": title or "Meditation",
                    "published_at": published,
                    "youtube_watch_url": _watch_url(video_id),
                    "youtube_thumbnail_url": _thumbnail_from_snippet(
                        snippet, video_id
                    ),
                }
            )
        page_token = res.get("nextPageToken")
        if not page_token:
            break

    if videos:
        videos = _keep_past_recordings(youtube, videos)

    videos.sort(
        key=lambda v: v["published_at"]
        or datetime.min.replace(tzinfo=timezone.utc)
    )
    return videos


def _video_payload(row: Dict[str, Any]) -> Dict[str, Any]:
    # For livestream VODs this is scheduledStartTime (when it was set to go
    # live), not YouTube's later VOD publish time.
    published = row.get("published_at")
    return {
        "video_id": row["video_id"],
        "title": row.get("title") or "",
        "published_at": published.isoformat()
        if isinstance(published, datetime)
        else None,
        "youtube_watch_url": row.get("youtube_watch_url") or "",
        "youtube_thumbnail_url": row.get("youtube_thumbnail_url") or "",
    }


def _config_session_date(raw: Any) -> Optional[str]:
    """Normalize config start_date / end_date to an ISO date string (YYYY-MM-DD)."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    # Accept full ISO timestamps; keep calendar date only for display stability.
    if "T" in text:
        text = text.split("T", 1)[0]
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"Invalid session date {raw!r}; use YYYY-MM-DD") from exc
    return text


def _slice_sessions(
    sessions_cfg: List[Any], videos: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    cursor = 0
    sessions_out: List[Dict[str, Any]] = []
    for spec in sessions_cfg:
        if not isinstance(spec, dict):
            continue
        count = int(spec.get("video_count") or 0)
        if count < 0:
            count = 0
        chunk = videos[cursor : cursor + count]
        cursor += count
        # Prefer start_date/end_date; also accept starts_at/ends_at aliases.
        starts_at = _config_session_date(
            spec.get("start_date", spec.get("starts_at"))
        )
        ends_at = _config_session_date(spec.get("end_date", spec.get("ends_at")))
        sessions_out.append(
            {
                "id": spec.get("id") or "",
                "label": spec.get("label") or "",
                "video_count": count,
                "starts_at": starts_at,
                "ends_at": ends_at,
                "videos": [_video_payload(row) for row in chunk],
            }
        )

    extra = len(videos) - cursor
    if extra > 0:
        print(
            f"year_recordings: omitting {extra} playlist videos beyond session counts",
            flush=True,
        )

    # Config is usually chronological; present most recent session first.
    sessions_out.sort(
        key=lambda s: (
            s.get("starts_at") or s.get("ends_at") or "",
            s.get("id") or "",
        ),
        reverse=True,
    )
    return sessions_out


def resolve_year_recordings(
    config_path: Optional[Path] = None,
    youtube_client=None,
    use_cache: bool = True,
    year: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Playlist videos for one year, sliced into sessions.

    ``year=None`` uses the newest year that has a ``playlist_id`` so older
    apps without year tabs still receive recordings. Pass ``year`` to load
    an upcoming empty season. Empty ``playlist_id`` returns the year shell
    with empty session video lists (tabs can still list upcoming seasons).

    Returns {year, title, playlist_id, years, sessions: [...]}.
    Session starts_at / ends_at come from config start_date / end_date (static).
    """
    config = _load_config(config_path)
    years_index = _years_index(config)
    year_cfg = _year_config(config, year)
    year_num = int(year_cfg.get("year") or 0)

    if use_cache and youtube_client is None:
        cached = _cache.get(year_num)
        if cached is not None and time.time() < float(cached.get("expires_at") or 0):
            payload = dict(cached.get("payload") or {})
            payload["years"] = years_index
            return payload

    playlist_id = (year_cfg.get("playlist_id") or "").strip()
    sessions_cfg = year_cfg.get("sessions") or []
    if not isinstance(sessions_cfg, list):
        raise ValueError("sessions must be an array")

    if not playlist_id:
        videos: List[Dict[str, Any]] = []
    else:

        def _resolve() -> List[Dict[str, Any]]:
            youtube = youtube_client if youtube_client is not None else _get_youtube()
            return _list_playlist_videos(youtube, playlist_id)

        if youtube_client is not None:
            videos = _resolve()
        else:
            with youtube_io_lock:
                videos = _call_with_network_retry(_resolve)

    payload = {
        "year": year_num,
        "title": (year_cfg.get("title") or "").strip(),
        "playlist_id": playlist_id,
        "years": years_index,
        "sessions": _slice_sessions(sessions_cfg, videos),
    }

    if use_cache and youtube_client is None:
        _cache[year_num] = {
            "expires_at": time.time() + CACHE_TTL_SECONDS,
            "payload": payload,
        }

    return payload
