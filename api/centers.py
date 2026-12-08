"""
In-memory SY Centers cache with nearby + city search helpers.
"""

from __future__ import annotations

import math
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from api.sycenters_client import SyCentersError, fetch_cache, fetch_center

DEFAULT_RADIUS_KM = 50.0
DEFAULT_CACHE_TTL_HOURS = 24.0
EARTH_RADIUS_KM = 6371.0

_lock = threading.Lock()
_cache_centers: List[Dict[str, Any]] = []
_cache_structure: Any = None
_cache_fetched_at: float = 0.0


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
    raw = os.environ.get("CENTERS_CACHE_TTL_HOURS", "").strip()
    hours = DEFAULT_CACHE_TTL_HOURS
    if raw:
        try:
            hours = float(raw)
        except ValueError:
            hours = DEFAULT_CACHE_TTL_HOURS
    if hours <= 0:
        hours = DEFAULT_CACHE_TTL_HOURS
    return hours * 3600.0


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


def reset_cache_for_tests() -> None:
    """Clear in-memory cache (unit tests only)."""
    global _cache_centers, _cache_structure, _cache_fetched_at
    with _lock:
        _cache_centers = []
        _cache_structure = None
        _cache_fetched_at = 0.0


def set_cache_for_tests(centers: List[Dict[str, Any]], structure: Any = None) -> None:
    """Inject cache rows without calling SY Centers (unit tests only)."""
    global _cache_centers, _cache_structure, _cache_fetched_at
    with _lock:
        _cache_centers = list(centers)
        _cache_structure = structure
        _cache_fetched_at = time.time()


def ensure_cache(*, force: bool = False) -> List[Dict[str, Any]]:
    """
    Return cached centers, refreshing from SY Centers when empty or past TTL.
    """
    global _cache_centers, _cache_structure, _cache_fetched_at
    with _lock:
        now = time.time()
        fresh = (
            _cache_centers
            and (now - _cache_fetched_at) < cache_ttl_seconds()
            and not force
        )
        if fresh:
            return list(_cache_centers)

    data = fetch_cache()
    centers = data.get("centers") or []
    if not isinstance(centers, list):
        raise SyCentersError("SY Centers /cache missing centers list", status_code=502)

    with _lock:
        _cache_centers = [c for c in centers if isinstance(c, dict)]
        _cache_structure = data.get("structure")
        _cache_fetched_at = time.time()
        return list(_cache_centers)


def nearby_centers(
    lat: float,
    lng: float,
    *,
    radius_km: Optional[float] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Centers within radius of lat/lng, nearest first."""
    radius = default_radius_km() if radius_km is None else float(radius_km)
    if radius <= 0:
        raise ValueError("radiusKm must be positive")
    limit = max(1, min(int(limit or 50), 200))

    centers = ensure_cache()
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
        "query": {"lat": lat, "lng": lng, "radiusKm": radius},
        "count": len(results),
        "results": results,
    }


def _text_matches(centers: List[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
    needle = query.strip().casefold()
    if not needle:
        return []
    hits = []
    for raw in centers:
        hay = " ".join(
            [
                str(raw.get("district") or ""),
                str(raw.get("name") or ""),
                str(raw.get("state") or ""),
                str(raw.get("country") or ""),
            ]
        ).casefold()
        if needle in hay:
            hits.append(raw)
    return hits


def _centroid(points: List[Tuple[float, float]]) -> Optional[Tuple[float, float]]:
    if not points:
        return None
    lat = sum(p[0] for p in points) / len(points)
    lng = sum(p[1] for p in points) / len(points)
    return (lat, lng)


def search_centers(
    query: str,
    *,
    radius_km: Optional[float] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """
    City/name search: match district/name/state/country, then optionally
    expand to all centers within radiusKm of the matched centroid.
    """
    q = (query or "").strip()
    if not q:
        raise ValueError("q is required")
    radius = default_radius_km() if radius_km is None else float(radius_km)
    if radius <= 0:
        raise ValueError("radiusKm must be positive")
    limit = max(1, min(int(limit or 50), 200))

    centers = ensure_cache()
    matches = _text_matches(centers, q)
    if not matches:
        return {
            "query": {"q": q, "radiusKm": radius},
            "count": 0,
            "results": [],
        }

    coords: List[Tuple[float, float]] = []
    for raw in matches:
        clat = _as_float(raw.get("lat"))
        clng = _as_float(raw.get("lng"))
        if clat is not None and clng is not None:
            coords.append((clat, clng))

    center_point = _centroid(coords)
    if center_point is None:
        # No usable coords — return pure text matches.
        results = [normalize_list_card(raw) for raw in matches[:limit]]
        return {
            "query": {"q": q, "radiusKm": radius},
            "count": len(results),
            "results": results,
        }

    lat, lng = center_point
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
            "q": q,
            "radiusKm": radius,
            "resolvedLat": round(lat, 6),
            "resolvedLng": round(lng, 6),
        },
        "count": len(results),
        "results": results,
    }


def get_center_detail(center_id: int) -> Dict[str, Any]:
    """Fetch one center from SY and normalize common fields."""
    payload = fetch_center(center_id)
    # SY detail wraps the row: { "success": true, "center": { ... } }
    raw = payload.get("center") if isinstance(payload, dict) else None
    if not isinstance(raw, dict):
        raw = payload if isinstance(payload, dict) else {}
    card = normalize_list_card(raw)
    # Keep extra SY fields under detail for future UI without leaking auth.
    extras = {
        k: v
        for k, v in raw.items()
        if k
        not in {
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
    }
    return {**card, "detail": extras}
