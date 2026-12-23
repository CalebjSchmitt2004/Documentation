"""Small helpers shared across the app."""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from typing import Any


# --------------------------------------------------------------------------
# time
# --------------------------------------------------------------------------
def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime | None = None) -> str:
    """ISO-8601 with a trailing Z, second precision."""
    dt = dt or utcnow()
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def human_date(value: Any, with_time: bool = False) -> str:
    dt = parse_iso(value) if isinstance(value, str) else value
    if not dt:
        return "—"
    local = dt.astimezone()
    if with_time:
        return local.strftime("%b %d, %Y %I:%M %p").replace(" 0", " ")
    return local.strftime("%b %d, %Y")


def relative_time(value: Any) -> str:
    dt = parse_iso(value) if isinstance(value, str) else value
    if not dt:
        return "—"
    delta = utcnow() - dt.astimezone(UTC)
    s = int(delta.total_seconds())
    if s < 60:
        return "just now"
    if s < 3600:
        m = s // 60
        return f"{m} minute{'s' if m != 1 else ''} ago"
    if s < 86400:
        h = s // 3600
        return f"{h} hour{'s' if h != 1 else ''} ago"
    if s < 86400 * 30:
        d = s // 86400
        return f"{d} day{'s' if d != 1 else ''} ago"
    if s < 86400 * 365:
        mo = s // (86400 * 30)
        return f"{mo} month{'s' if mo != 1 else ''} ago"
    y = s // (86400 * 365)
    return f"{y} year{'s' if y != 1 else ''} ago"


def days_until(value: Any) -> int | None:
    dt = parse_iso(value) if isinstance(value, str) else value
    if not dt:
        return None
    return (dt.date() - utcnow().date()).days


# --------------------------------------------------------------------------
# strings
# --------------------------------------------------------------------------
_slug_re = re.compile(r"[^a-z0-9]+")


def slugify(value: str, fallback: str = "item") -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode()
    text = _slug_re.sub("-", text.lower()).strip("-")
    return text or fallback


def safe_filename(name: str, fallback: str = "file") -> str:
    """Keep the *exact* extension, strip path traversal, keep characters."""
    name = str(name or "").replace("\\", "/").split("/")[-1].strip()
    name = name.replace("\x00", "")
    name = re.sub(r"[\r\n\t]", " ", name)
    if name in {"", ".", ".."}:
        return fallback
    # Windows-hostile characters are replaced but the extension is preserved.
    name = re.sub(r'[<>:"|?*]', "_", name)
    return name[:180]


def human_size(num: float | None) -> str:
    if not num:
        return "0 B"
    num = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} TB"


def initials(name: str) -> str:
    parts = [p for p in re.split(r"[\s\-_]+", str(name or "")) if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[1][0]).upper()


def coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on", "y"}


def as_list(value: Any) -> list:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return value
    return [value]


def trim(value: Any, limit: int = 160) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"
