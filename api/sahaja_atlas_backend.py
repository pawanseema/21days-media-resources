"""
Sahaja Atlas catalog: GeoJSON snapshot + per-event detail.

Default Upcoming catalog remains SY Centers. This backend is selected with
CENTERS_BACKEND=sahaja_atlas or ?source=sahaja_atlas.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from api.centers import normalize_list_card
from api.centers_backend import BACKEND_SAHAJA_ATLAS
from api.sahaja_atlas_client import (
    SahajaAtlasError,
    fetch_all_event_features,
    fetch_event,
)

DEFAULT_CACHE_TTL_HOURS = 6.0

_WEEKDAYS = {
    "MO": "MONDAY",
    "TU": "TUESDAY",
    "WE": "WEDNESDAY",
    "TH": "THURSDAY",
    "FR": "FRIDAY",
    "SA": "SATURDAY",
    "SU": "SUNDAY",
}

_LIST_KEYS = {
    "id",
    "name",
    "country",
    "state",
    "district",
    "lat",
    "lng",
    "time_day",
    "time_hour",
    "timeDay",
    "timeHour",
}

_lock = threading.Lock()
_cache_rows: List[Dict[str, Any]] = []
_cache_fetched_at: float = 0.0


def cache_ttl_seconds() -> float:
    raw = os.environ.get("SAHAJA_ATLAS_CACHE_TTL_HOURS", "").strip()
    hours = DEFAULT_CACHE_TTL_HOURS
    if raw:
        try:
            hours = float(raw)
        except ValueError:
            hours = DEFAULT_CACHE_TTL_HOURS
    if hours <= 0:
        hours = DEFAULT_CACHE_TTL_HOURS
    return hours * 3600.0


def reset_atlas_cache_for_tests() -> None:
    global _cache_rows, _cache_fetched_at
    with _lock:
        _cache_rows = []
        _cache_fetched_at = 0.0


def set_atlas_cache_for_tests(rows: List[Dict[str, Any]]) -> None:
    global _cache_rows, _cache_fetched_at
    with _lock:
        _cache_rows = list(rows)
        _cache_fetched_at = time.time()


def _as_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _coords_from_feature(feature: Dict[str, Any], address: Dict[str, Any]) -> tuple[Optional[float], Optional[float]]:
    geom = feature.get("geometry")
    if isinstance(geom, dict) and geom.get("type") == "Point":
        coords = geom.get("coordinates")
        if isinstance(coords, (list, tuple)) and len(coords) >= 2:
            lng = _as_float(coords[0])
            lat = _as_float(coords[1])
            if lat is not None and lng is not None:
                return lat, lng
    lat = _as_float(address.get("latitude"))
    lng = _as_float(address.get("longitude"))
    return lat, lng


def _time_day(schedule: Dict[str, Any]) -> str:
    days = schedule.get("weekdays") or []
    if not isinstance(days, list):
        return ""
    names = [_WEEKDAYS.get(str(day).strip().upper(), "") for day in days]
    return ", ".join(name for name in names if name)


def _parse_hhmm(text: str) -> Optional[int]:
    raw = (text or "").strip()
    if not raw:
        return None
    if "T" in raw:
        raw = raw.split("T", 1)[1]
    raw = raw.replace("Z", "").split("+", 1)[0].split("-", 1)[0]
    parts = raw.split(":")
    try:
        hour = int(parts[0])
        minute = int(parts[1]) if len(parts) > 1 else 0
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour * 100 + minute


def _time_hour(schedule: Dict[str, Any]) -> Optional[int]:
    first = str(schedule.get("firstDate") or "").strip()
    tz_name = str(schedule.get("firstDate_tz") or "").strip()
    if first:
        parsed = _parse_hhmm(first)
        if "T" in first:
            try:
                stamp = first.replace("Z", "+00:00")
                dt = datetime.fromisoformat(stamp)
                if tz_name:
                    try:
                        dt = dt.astimezone(ZoneInfo(tz_name))
                    except ZoneInfoNotFoundError:
                        pass
                elif dt.tzinfo is None:
                    pass
                else:
                    pass
                return dt.hour * 100 + dt.minute
            except ValueError:
                if parsed is not None:
                    return parsed
        elif parsed is not None:
            return parsed
    upcoming = schedule.get("upcomingDates") or []
    if isinstance(upcoming, list) and upcoming:
        return _parse_hhmm(str(upcoming[0]))
    return None


def feature_to_row(feature: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Map a GeoJSON feature (or event doc) to a list-card row. None if unusable."""
    props = feature.get("properties")
    event = props if isinstance(props, dict) else feature
    if not isinstance(event, dict):
        return None
    if str(event.get("eventType") or "").strip().lower() == "online":
        return None
    if event.get("inactive") is True:
        return None

    event_id = feature.get("id", event.get("id"))
    address = _as_dict(event.get("address"))
    lat, lng = _coords_from_feature(feature, address)
    if lat is None or lng is None:
        return None

    name = (event.get("title") or address.get("venueName") or "").strip()
    schedule = _as_dict(event.get("schedule"))
    return {
        "id": event_id,
        "name": name,
        "country": address.get("country") or "",
        "state": address.get("region") or "",
        "district": address.get("city") or "",
        "lat": lat,
        "lng": lng,
        "time_day": _time_day(schedule),
        "time_hour": _time_hour(schedule),
        "address": address.get("street") or "",
        "venueName": address.get("venueName") or "",
        "room": address.get("room") or "",
        "postCode": address.get("postCode") or "",
        "website": event.get("website") or event.get("webUrl") or "",
        "contactName": event.get("contactName") or "",
        "contactEmail": event.get("contactEmail") or "",
        "contactPhone": event.get("contactPhone") or "",
        "eventType": event.get("eventType") or "",
    }


def event_to_detail(raw: Dict[str, Any]) -> Dict[str, Any]:
    row = feature_to_row(raw)
    if row is None:
        raise SahajaAtlasError("Sahaja Atlas event is not an in-person mappable class", status_code=404)
    card = normalize_list_card(row)
    extras = {k: v for k, v in row.items() if k not in _LIST_KEYS}
    address = _as_dict(raw.get("address"))
    extras.setdefault("address", address.get("street") or row.get("address") or "")
    extras.setdefault("contact_1_name", raw.get("contactName") or "")
    extras.setdefault("contact_1_email", raw.get("contactEmail") or "")
    extras.setdefault("contact_1_phone", raw.get("contactPhone") or "")
    extras.setdefault("website", raw.get("website") or raw.get("webUrl") or "")
    extras.setdefault("webUrl", raw.get("webUrl") or "")
    extras.setdefault("calendarFeedUrl", raw.get("calendarFeedUrl") or "")
    extras.setdefault("languages", raw.get("languages") or [])
    extras.setdefault("schedule", raw.get("schedule") or {})
    return {**card, "source": BACKEND_SAHAJA_ATLAS, "detail": extras}


def ensure_atlas_cache(*, force: bool = False) -> List[Dict[str, Any]]:
    global _cache_rows, _cache_fetched_at
    with _lock:
        now = time.time()
        fresh = _cache_rows and (now - _cache_fetched_at) < cache_ttl_seconds() and not force
        if fresh:
            return list(_cache_rows)

    features = fetch_all_event_features()
    rows: List[Dict[str, Any]] = []
    for feature in features:
        row = feature_to_row(feature)
        if row is not None:
            rows.append(row)

    with _lock:
        _cache_rows = rows
        _cache_fetched_at = time.time()
        return list(_cache_rows)


class SahajaAtlasBackend:
    name = BACKEND_SAHAJA_ATLAS

    def list_rows(self, *, force: bool = False) -> List[Dict[str, Any]]:
        return ensure_atlas_cache(force=force)

    def fetch_detail(self, center_id: int) -> Dict[str, Any]:
        return event_to_detail(fetch_event(center_id))
