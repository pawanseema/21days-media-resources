"""
Switchable catalogs for Upcoming in-person meetings.

Public URLs stay /api/centers/*. CENTERS_BACKEND picks the snapshot:
  sycenters     — current SY Centers /cache (default)
  sahaja_atlas  — Sahaja Atlas events GeoJSON snapshot

Do not merge catalogs. Numeric ids collide across sources.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Protocol

BACKEND_SYCENTERS = "sycenters"
BACKEND_SAHAJA_ATLAS = "sahaja_atlas"

_ATLAS_ALIASES = frozenset({"sahaja_atlas", "sahaja-atlas", "atlas"})


class CentersBackend(Protocol):
    """Worldwide snapshot + per-id detail. Nearby/search stay in centers.py."""

    name: str

    def list_rows(self, *, force: bool = False) -> List[Dict[str, Any]]:
        """Cached worldwide rows in list-card shape (id, name, lat, lng, …)."""

    def fetch_detail(self, center_id: int) -> Dict[str, Any]:
        """Normalized card plus extra fields under detail."""


class AtlasBackendNotReadyError(Exception):
    """CENTERS_BACKEND requests Sahaja Atlas before that implementation exists."""


def resolve_backend_name(raw: str | None = None) -> str:
    text = (raw if raw is not None else os.environ.get("CENTERS_BACKEND", "")).strip()
    if not text:
        return BACKEND_SYCENTERS
    key = text.casefold().replace("-", "_")
    if key in _ATLAS_ALIASES:
        return BACKEND_SAHAJA_ATLAS
    if key == BACKEND_SYCENTERS:
        return BACKEND_SYCENTERS
    raise ValueError(
        f"Unknown CENTERS_BACKEND {raw!r}; use sycenters or sahaja_atlas"
    )


def get_backend(source: str | None = None) -> CentersBackend:
    """Return the catalog for env/flag, or an explicit source override."""
    name = resolve_backend_name(source)
    if name == BACKEND_SAHAJA_ATLAS:
        from api.sahaja_atlas_backend import SahajaAtlasBackend

        return SahajaAtlasBackend()
    from api.sycenters_backend import SyCentersBackend

    return SyCentersBackend()
