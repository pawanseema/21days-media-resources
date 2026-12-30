"""
SY Centers catalog: one /cache dump, in-memory TTL, per-id detail.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List

import os

from api.centers_backend import BACKEND_SYCENTERS
from api.sycenters_client import SyCentersError, fetch_cache, fetch_center

DEFAULT_CACHE_TTL_HOURS = 24.0

_lock = threading.Lock()
_cache_centers: List[Dict[str, Any]] = []
_cache_structure: Any = None
_cache_fetched_at: float = 0.0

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
    """Return cached centers, refreshing from SY Centers when empty or past TTL."""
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


class SyCentersBackend:
    name = BACKEND_SYCENTERS

    def list_rows(self, *, force: bool = False) -> List[Dict[str, Any]]:
        return ensure_cache(force=force)

    def fetch_detail(self, center_id: int) -> Dict[str, Any]:
        payload = fetch_center(center_id)
        raw = payload.get("center") if isinstance(payload, dict) else None
        if not isinstance(raw, dict):
            raw = payload if isinstance(payload, dict) else {}
        from api.centers import normalize_list_card

        card = normalize_list_card(raw)
        extras = {k: v for k, v in raw.items() if k not in _LIST_KEYS}
        return {**card, "source": self.name, "detail": extras}
