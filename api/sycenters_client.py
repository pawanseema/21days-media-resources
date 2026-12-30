"""
HTTP client for https://sycenters.org/api (credentials stay server-side).
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

import requests

from config import load_sycenters_access_token, load_sycenters_app_key

DEFAULT_BASE_URL = "https://sycenters.org/api"
DEFAULT_TIMEOUT_SEC = 60
DEFAULT_USER_AGENT = "21days-media-resources/1.0 (https://www.explore21days.org)"


class SyCentersError(Exception):
    """Upstream SY Centers API failure (do not expose raw headers to clients)."""

    def __init__(self, message: str, *, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


def _base_url() -> str:
    return (os.environ.get("SYCENTERS_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")


def _auth_headers() -> Dict[str, str]:
    app_key = load_sycenters_app_key()
    access_token = load_sycenters_access_token()
    if not app_key or not access_token:
        raise SyCentersError(
            "SY Centers credentials are not configured",
            status_code=503,
        )
    return {
        "app": app_key,
        "accessToken": access_token,
        "Accept": "application/json",
        "User-Agent": DEFAULT_USER_AGENT,
    }


def _get(path: str, *, timeout: float = DEFAULT_TIMEOUT_SEC) -> Any:
    url = f"{_base_url()}{path}"
    try:
        session = requests.Session()
        session.trust_env = False
        response = session.get(
            url,
            headers=_auth_headers(),
            timeout=timeout,
        )
    except requests.RequestException as exc:
        print(f"SY Centers request failed: {exc}", flush=True)
        raise SyCentersError(f"SY Centers request failed: {exc}", status_code=502) from exc

    if response.status_code == 401:
        raise SyCentersError("SY Centers unauthorized", status_code=401)
    if response.status_code == 404:
        raise SyCentersError("Center not found", status_code=404)
    if response.status_code >= 400:
        raise SyCentersError(
            f"SY Centers error (HTTP {response.status_code})",
            status_code=502,
        )

    try:
        return response.json()
    except ValueError as exc:
        raise SyCentersError("SY Centers returned invalid JSON", status_code=502) from exc


def fetch_cache() -> Dict[str, Any]:
    """GET /cache — full centers list + country/state/district structure."""
    data = _get("/cache")
    if not isinstance(data, dict):
        raise SyCentersError("SY Centers /cache returned unexpected payload", status_code=502)
    centers = data.get("centers")
    if not isinstance(centers, list):
        raise SyCentersError("SY Centers /cache missing centers list", status_code=502)
    return data


def fetch_center(center_id: int) -> Dict[str, Any]:
    """GET /centers/{centerId} — detail for one center."""
    data = _get(f"/centers/{int(center_id)}")
    if not isinstance(data, dict):
        raise SyCentersError("SY Centers center detail returned unexpected payload", status_code=502)
    return data
