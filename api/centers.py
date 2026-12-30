"""
In-memory nearby + geocoded city search over a switchable centers backend.

Default catalog is SY Centers. Sahaja Atlas is a later backend behind the
same /api/centers URLs (CENTERS_BACKEND).
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Optional, Tuple

from api.centers_backend import get_backend, resolve_backend_name
from api.sycenters_backend import (  # noqa: F401 — tests import these from here
    reset_cache_for_tests,
    set_cache_for_tests,
)

DEFAULT_RADIUS_KM = 50.0
EARTH_RADIUS_KM = 6371.0


def default_radius_km() -> float:
    raw = os.environ.get("CENTERS_DEFAULT_RADIUS_KM", "").strip()
    if not raw:
        return DEFAULT_RADIUS_KM
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_RADIUS_KM
    return value if value > 0 else DEFAULT_RADIUS_KM


def cache_ttl_seconds() -> float:
    """SY Centers snapshot TTL (hours → seconds). Atlas will have its own."""
    from api.sycenters_backend import cache_ttl_seconds as sy_ttl

    return sy_ttl()


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two WGS84 points in kilometers."""
    rlat1, rlng1, rlat2, rlng2 = map(math.radians, (lat1, lng1, lat2, lng2))
    dlat = rlat2 - rlat1
    dlng = rlng2 - rlng1
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(rlat1) * math.cos(rlat2) * math.sin(dlng / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def _as_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_list_card(
    raw: Dict[str, Any],
    *,
    distance_km: Optional[float] = None,
) -> Dict[str, Any]:
    """Stable card shape for mobile/web list UIs."""
    card: Dict[str, Any] = {
        "id": raw.get("id"),
        "name": raw.get("name") or "",
        "country": raw.get("country") or "",
        "state": raw.get("state") or "",
        "district": raw.get("district") or "",
        "lat": _as_float(raw.get("lat")),
        "lng": _as_float(raw.get("lng")),
        "timeDay": raw.get("time_day") or raw.get("timeDay") or "",
        "timeHour": raw.get("time_hour") if "time_hour" in raw else raw.get("timeHour"),
    }
    if distance_km is not None:
        card["distanceKm"] = round(float(distance_km), 2)
    return card


def _query_source(source: Optional[str] = None) -> str:
    return resolve_backend_name(source)


def nearby_centers(
    lat: float,
    lng: float,
    *,
    radius_km: Optional[float] = None,
    limit: int = 50,
    source: Optional[str] = None,
) -> Dict[str, Any]:
    """Centers within radius of lat/lng, nearest first."""
    radius = default_radius_km() if radius_km is None else float(radius_km)
    if radius <= 0:
        raise ValueError("radiusKm must be positive")
    limit = max(1, min(int(limit or 50), 200))
    backend = get_backend(source)

    centers = backend.list_rows()
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for raw in centers:
        clat = _as_float(raw.get("lat"))
        clng = _as_float(raw.get("lng"))
        if clat is None or clng is None:
            continue
        dist = haversine_km(lat, lng, clat, clng)
        if dist <= radius:
            scored.append((dist, normalize_list_card(raw, distance_km=dist)))

    scored.sort(key=lambda item: (item[0], str(item[1].get("name") or "").casefold()))
    results = [card for _, card in scored[:limit]]
    return {
        "query": {
            "lat": lat,
            "lng": lng,
            "radiusKm": radius,
            "source": backend.name,
        },
        "count": len(results),
        "results": results,
    }


def search_centers(
    query: str,
    *,
    radius_km: Optional[float] = None,
    limit: int = 50,
    bias_lat: Optional[float] = None,
    bias_lng: Optional[float] = None,
    source: Optional[str] = None,
) -> Dict[str, Any]:
    """
    City search: geocode q to lat/lng, then nearby within radiusKm.

    Does not require a SY Center named after the city. Optional bias_lat /
    bias_lng pick the nearest duplicate city (Tracy CA vs Tracy MN).
    """
    from api.geocode import geocode_city

    q = (query or "").strip()
    if not q:
        raise ValueError("q is required")
    radius = default_radius_km() if radius_km is None else float(radius_km)
    if radius <= 0:
        raise ValueError("radiusKm must be positive")
    limit = max(1, min(int(limit or 50), 200))
    backend_name = _query_source(source)

    place = geocode_city(q, bias_lat=bias_lat, bias_lng=bias_lng)
    if place is None:
        return {
            "query": {
                "q": q,
                "radiusKm": radius,
                "geocodeStatus": "not_found",
                "source": backend_name,
            },
            "count": 0,
            "results": [],
        }

    payload = nearby_centers(
        place.lat, place.lng, radius_km=radius, limit=limit, source=source
    )
    payload["query"] = {
        "q": q,
        "radiusKm": radius,
        "resolvedLat": round(place.lat, 6),
        "resolvedLng": round(place.lng, 6),
        "resolvedName": place.display_name,
        "geocodeStatus": "ok",
        "source": payload["query"].get("source") or backend_name,
    }
    return payload


def get_center_detail(center_id: int, *, source: Optional[str] = None) -> Dict[str, Any]:
    """Fetch one center from the active catalog and normalize common fields."""
    return get_backend(source).fetch_detail(center_id)
