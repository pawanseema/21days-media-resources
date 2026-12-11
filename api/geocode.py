"""
Geocode a typed city to lat/lng (Nominatim / OpenStreetMap).

Used by city search so "Tracy" or "Tracy, CA" can find nearby SY Centers
even when no center is named Tracy. Does not call SY Centers.
"""

from __future__ import annotations

import math
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import requests

_EARTH_RADIUS_KM = 6371.0

DEFAULT_NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
DEFAULT_USER_AGENT = "21days-media-resources/1.0 (https://www.explore21days.org)"
DEFAULT_TIMEOUT_SEC = 10
DEFAULT_CACHE_TTL_HOURS = 24.0
NOMINATIM_MIN_INTERVAL_SEC = 1.05

# Nominatim treats "CA" as Canada. Expand USPS codes to full names so
# "Tracy, CA" resolves to Tracy, California. Do not expand IN — that is
# India ("Pune, IN"); "Gary, IN" still geocodes to Indiana without expansion.
_DO_NOT_EXPAND = {"in"}

_US_STATE_NAMES = {
    "al": "Alabama",
    "ak": "Alaska",
    "az": "Arizona",
    "ar": "Arkansas",
    "ca": "California",
    "co": "Colorado",
    "ct": "Connecticut",
    "de": "Delaware",
    "dc": "District of Columbia",
    "fl": "Florida",
    "ga": "Georgia",
    "hi": "Hawaii",
    "id": "Idaho",
    "il": "Illinois",
    "in": "Indiana",
    "ia": "Iowa",
    "ks": "Kansas",
    "ky": "Kentucky",
    "la": "Louisiana",
    "me": "Maine",
    "md": "Maryland",
    "ma": "Massachusetts",
    "mi": "Michigan",
    "mn": "Minnesota",
    "ms": "Mississippi",
    "mo": "Missouri",
    "mt": "Montana",
    "ne": "Nebraska",
    "nv": "Nevada",
    "nh": "New Hampshire",
    "nj": "New Jersey",
    "nm": "New Mexico",
    "ny": "New York",
    "nc": "North Carolina",
    "nd": "North Dakota",
    "oh": "Ohio",
    "ok": "Oklahoma",
    "or": "Oregon",
    "pa": "Pennsylvania",
    "ri": "Rhode Island",
    "sc": "South Carolina",
    "sd": "South Dakota",
    "tn": "Tennessee",
    "tx": "Texas",
    "ut": "Utah",
    "vt": "Vermont",
    "va": "Virginia",
    "wa": "Washington",
    "wv": "West Virginia",
    "wi": "Wisconsin",
    "wy": "Wyoming",
}

_STATE_ABBREV_RE = re.compile(
    r"(^|,\s*)([A-Za-z]{2})(?=\s*,|\s*$)",
    re.IGNORECASE,
)


class GeocodeError(Exception):
    """Geocoder failed (do not treat as 'no centers nearby')."""


@dataclass(frozen=True)
class GeocodedPlace:
    lat: float
    lng: float
    display_name: str
    country_code: str = ""
    state: str = ""


_lock = threading.Lock()
_hits_cache: Dict[str, Tuple[float, List[GeocodedPlace]]] = {}
_last_request_at = 0.0


def reset_geocode_cache_for_tests() -> None:
    """Clear in-memory geocode cache (unit tests only)."""
    global _last_request_at
    with _lock:
        _hits_cache.clear()
        _last_request_at = 0.0


def expand_us_state_abbreviations(query: str) -> str:
    """Turn 'Tracy, CA' into 'Tracy, California' (first 2-letter token only)."""
    text = " ".join((query or "").strip().split())
    if not text:
        return text

    def repl(match: re.Match) -> str:
        prefix, abbr = match.group(1), match.group(2)
        key = abbr.casefold()
        if key in _DO_NOT_EXPAND:
            return match.group(0)
        name = _US_STATE_NAMES.get(key)
        if not name:
            return match.group(0)
        return f"{prefix}{name}"

    return _STATE_ABBREV_RE.sub(repl, text, count=1)


def _cache_ttl_seconds() -> float:
    raw = os.environ.get("GEOCODE_CACHE_TTL_HOURS", "").strip()
    hours = DEFAULT_CACHE_TTL_HOURS
    if raw:
        try:
            hours = float(raw)
        except ValueError:
            hours = DEFAULT_CACHE_TTL_HOURS
    if hours <= 0:
        hours = DEFAULT_CACHE_TTL_HOURS
    return hours * 3600.0


def _nominatim_url() -> str:
    return (os.environ.get("GEOCODE_URL") or DEFAULT_NOMINATIM_URL).rstrip("/")


def _user_agent() -> str:
    return (os.environ.get("GEOCODE_USER_AGENT") or DEFAULT_USER_AGENT).strip()


def _parse_hits(payload: Any) -> List[GeocodedPlace]:
    if not isinstance(payload, list):
        return []
    places: List[GeocodedPlace] = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        try:
            lat = float(row.get("lat"))
            lng = float(row.get("lon"))
        except (TypeError, ValueError):
            continue
        if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lng <= 180.0):
            continue
        address = row.get("address") if isinstance(row.get("address"), dict) else {}
        places.append(
            GeocodedPlace(
                lat=lat,
                lng=lng,
                display_name=str(row.get("display_name") or "").strip(),
                country_code=str(address.get("country_code") or "").casefold(),
                state=str(address.get("state") or "").strip(),
            )
        )
    return places


def _fetch_nominatim(query: str) -> List[GeocodedPlace]:
    """One Nominatim search. Rate-limited; raises GeocodeError on transport failure."""
    global _last_request_at
    url = _nominatim_url()
    headers = {
        "User-Agent": _user_agent(),
        "Accept": "application/json",
    }
    params = {
        "q": query,
        "format": "json",
        "limit": 8,
        "addressdetails": 1,
    }
    with _lock:
        wait = NOMINATIM_MIN_INTERVAL_SEC - (time.time() - _last_request_at)
        if wait > 0:
            time.sleep(wait)
        try:
            response = requests.get(
                url,
                headers=headers,
                params=params,
                timeout=DEFAULT_TIMEOUT_SEC,
            )
        except requests.RequestException as exc:
            raise GeocodeError(f"Geocoder request failed: {exc}") from exc
        finally:
            _last_request_at = time.time()

    if response.status_code >= 400:
        raise GeocodeError(f"Geocoder error (HTTP {response.status_code})")
    try:
        payload = response.json()
    except ValueError as exc:
        raise GeocodeError("Geocoder returned invalid JSON") from exc
    return _parse_hits(payload)


def _cached_hits(query: str) -> List[GeocodedPlace]:
    key = query.casefold()
    now = time.time()
    ttl = _cache_ttl_seconds()
    with _lock:
        cached = _hits_cache.get(key)
        if cached and (now - cached[0]) < ttl:
            return list(cached[1])

    hits = _fetch_nominatim(query)
    with _lock:
        _hits_cache[key] = (time.time(), list(hits))
    return hits


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    rlat1, rlng1, rlat2, rlng2 = map(math.radians, (lat1, lng1, lat2, lng2))
    dlat = rlat2 - rlat1
    dlng = rlng2 - rlng1
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(rlat1) * math.cos(rlat2) * math.sin(dlng / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def select_place(
    places: List[GeocodedPlace],
    *,
    bias_lat: Optional[float] = None,
    bias_lng: Optional[float] = None,
) -> Optional[GeocodedPlace]:
    """Pick one candidate: closest to bias, else Nominatim's first (importance)."""
    if not places:
        return None
    if bias_lat is None or bias_lng is None:
        return places[0]
    return min(
        places,
        key=lambda place: _haversine_km(bias_lat, bias_lng, place.lat, place.lng),
    )


def geocode_city(
    query: str,
    *,
    bias_lat: Optional[float] = None,
    bias_lng: Optional[float] = None,
) -> Optional[GeocodedPlace]:
    """
    Resolve a city string to coordinates.

    Accepts 'Tracy', 'Tracy, CA', and 'Tracy, CA, USA'. Returns None when
    the geocoder finds no place. Optional bias_lat/bias_lng pick the nearest
    duplicate (Tracy CA vs Tracy MN).
    """
    raw = " ".join((query or "").strip().split())
    if not raw:
        return None
    expanded = expand_us_state_abbreviations(raw)
    hits = _cached_hits(expanded)
    if not hits and expanded != raw:
        hits = _cached_hits(raw)
    return select_place(hits, bias_lat=bias_lat, bias_lng=bias_lng)
