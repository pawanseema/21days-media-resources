"""
In-app / website banners from config/notices.json.

Edit that file and deploy Cloud Run to publish. Clients render a generic
notice (id, title, body, optional tab CTA) and remember dismiss locally.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = _PROJECT_ROOT / "config" / "notices.json"
_ALLOWED_CTA = frozenset({"live", "explore", "recordings", "wisdom"})


def _load_config(path: Optional[Path] = None) -> Dict[str, Any]:
    config_path = Path(
        os.environ.get("NOTICES_CONFIG", str(path or DEFAULT_CONFIG_PATH))
    )
    with config_path.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("notices.json must be a JSON object")
    notices = data.get("notices")
    if notices is None:
        return {"notices": []}
    if not isinstance(notices, list):
        raise ValueError("notices.json must include a notices array")
    return data


def _parse_calendar_date(raw: Any) -> Optional[date]:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if "T" in text:
        text = text.split("T", 1)[0]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"Invalid notice date {raw!r}; use YYYY-MM-DD") from exc


def _is_active(entry: Dict[str, Any], today: date) -> bool:
    starts = _parse_calendar_date(entry.get("starts_at"))
    ends = _parse_calendar_date(entry.get("ends_at"))
    if starts is not None and today < starts:
        return False
    if ends is not None and today > ends:
        return False
    return True


def _notice_payload(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    notice_id = str(entry.get("id") or "").strip()
    title = str(entry.get("title") or "").strip()
    body = str(entry.get("body") or "").strip()
    if not notice_id or not title:
        return None
    payload: Dict[str, Any] = {
        "id": notice_id,
        "title": title,
        "body": body,
    }
    cta = str(entry.get("cta") or "").strip().lower()
    if cta in _ALLOWED_CTA:
        payload["cta"] = cta
        label = str(entry.get("cta_label") or "").strip()
        if label:
            payload["cta_label"] = label
    return payload


def list_active_notices(
    path: Optional[Path] = None,
    today: Optional[date] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """Return currently active notices in file order."""
    if today is None:
        today = datetime.now(timezone.utc).date()
    try:
        config = _load_config(path)
    except FileNotFoundError:
        return {"notices": []}

    out: List[Dict[str, Any]] = []
    for entry in config.get("notices") or []:
        if not isinstance(entry, dict):
            continue
        if not _is_active(entry, today):
            continue
        payload = _notice_payload(entry)
        if payload:
            out.append(payload)
    return {"notices": out}
