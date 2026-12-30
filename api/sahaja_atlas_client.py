"""
HTTP client for Sahaja Atlas (Sahaj Cloud). Credentials stay server-side.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import requests

from config import load_sahaja_atlas_api_key

DEFAULT_BASE_URL = "https://cloud.sydevelopers.com"
DEFAULT_TIMEOUT_SEC = 45
GEOJSON_PAGE_SIZE = 2000
GEOJSON_MAX_PAGES = 50

# List snapshot: published offline classes with coordinates. Bracket select is
# required by GET /api/events/geojson.
_GEOJSON_SELECT = {
    "select[id]": "true",
    "select[title]": "true",
    "select[eventType]": "true",
    "select[inactive]": "true",
    "select[address][latitude]": "true",
    "select[address][longitude]": "true",
    "select[address][city]": "true",
    "select[address][country]": "true",
    "select[address][region]": "true",
    "select[address][street]": "true",
    "select[address][venueName]": "true",
    "select[address][room]": "true",
    "select[address][postCode]": "true",
    "select[schedule]": "true",
    "where[eventType][equals]": "offline",
}


class SahajaAtlasError(Exception):
    """Upstream Sahaja Atlas failure (do not expose auth headers)."""

    def __init__(self, message: str, *, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


def _base_url() -> str:
    return (os.environ.get("SAHAJA_ATLAS_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")


def _auth_headers() -> Dict[str, str]:
    api_key = load_sahaja_atlas_api_key()
    if not api_key:
        raise SahajaAtlasError(
            "Sahaja Atlas credentials are not configured",
            status_code=503,
        )
    return {
        "Authorization": f"clients API-Key {api_key}",
        "Accept": "application/json",
    }


def _get(path: str, *, params: Optional[Dict[str, Any]] = None, timeout: float = DEFAULT_TIMEOUT_SEC) -> Any:
    url = f"{_base_url()}{path}"
    try:
        response = requests.get(
            url,
            headers=_auth_headers(),
            params=params,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise SahajaAtlasError(f"Sahaja Atlas request failed: {exc}", status_code=502) from exc

    if response.status_code == 401:
        raise SahajaAtlasError("Sahaja Atlas unauthorized", status_code=401)
    if response.status_code == 403:
        raise SahajaAtlasError("Sahaja Atlas forbidden", status_code=403)
    if response.status_code == 404:
        raise SahajaAtlasError("Event not found", status_code=404)
    if response.status_code >= 400:
        raise SahajaAtlasError(
            f"Sahaja Atlas error (HTTP {response.status_code})",
            status_code=502,
        )

    try:
        return response.json()
    except ValueError as exc:
        raise SahajaAtlasError("Sahaja Atlas returned invalid JSON", status_code=502) from exc


def fetch_events_geojson_page(
    *,
    page: int = 1,
    limit: int = GEOJSON_PAGE_SIZE,
) -> Dict[str, Any]:
    """One page of GET /api/events/geojson (published events as features)."""
    params = {
        **_GEOJSON_SELECT,
        "limit": max(1, min(int(limit), GEOJSON_PAGE_SIZE)),
        "page": max(1, int(page)),
        "depth": 0,
    }
    data = _get("/api/events/geojson", params=params)
    if not isinstance(data, dict):
        raise SahajaAtlasError("Sahaja Atlas geojson returned unexpected payload", status_code=502)
    return data


def fetch_all_event_features() -> List[Dict[str, Any]]:
    """Page geojson until complete. Used to build the worldwide snapshot."""
    features: List[Dict[str, Any]] = []
    page = 1
    while page <= GEOJSON_MAX_PAGES:
        payload = fetch_events_geojson_page(page=page, limit=GEOJSON_PAGE_SIZE)
        chunk = payload.get("features") or []
        if not isinstance(chunk, list):
            raise SahajaAtlasError("Sahaja Atlas geojson missing features list", status_code=502)
        features.extend(item for item in chunk if isinstance(item, dict))
        if not payload.get("hasNextPage"):
            return features
        next_page = payload.get("nextPage")
        page = int(next_page) if next_page else page + 1
    raise SahajaAtlasError(
        f"Sahaja Atlas geojson exceeded {GEOJSON_MAX_PAGES} pages",
        status_code=502,
    )


def fetch_event(event_id: int) -> Dict[str, Any]:
    """GET /api/events/{id} — one class. Unwraps {doc: ...} if present."""
    data = _get(f"/api/events/{int(event_id)}")
    if not isinstance(data, dict):
        raise SahajaAtlasError("Sahaja Atlas event detail returned unexpected payload", status_code=502)
    raw = data.get("doc") if isinstance(data.get("doc"), dict) else data
    return raw


def geojson_query_string() -> str:
    """Debug helper; does not include the API key."""
    return urlencode(_GEOJSON_SELECT)
