"""Small parsing helpers shared by the cloud client and the Open API model."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Final

NUMBER_SENTINELS: Final = {
    "",
    "-",
    "--",
    "null",
    "none",
    "n/a",
    "na",
    "nan",
    "unknown",
    "offline",
}


def clean_text(value: Any) -> str | None:
    """Return a stripped string, or None for empty and placeholder values."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text or text.lower() in NUMBER_SENTINELS:
        return None
    return text


def parse_utc_offset(value: Any) -> timezone | None:
    """Return the fixed offset of a plant time zone, e.g. ``UTC+08:00``.

    ``devices/list`` reports the plant time zone in this form. A value without
    an offset (or an unsupported one) returns ``None`` so callers fall back to
    the server clock instead of inventing a zone.
    """
    text = clean_text(value)
    if text is None:
        return None
    match = re.fullmatch(
        r"(?:UTC|GMT)?\s*([+-])(\d{1,2})(?::?(\d{2}))?", text, re.IGNORECASE
    )
    if match is None:
        return None
    sign = 1 if match.group(1) == "+" else -1
    hours = int(match.group(2))
    minutes = int(match.group(3) or 0)
    if hours > 14 or minutes > 59:
        return None
    return timezone(sign * timedelta(hours=hours, minutes=minutes))


def parse_datetime(value: Any) -> datetime | None:
    """Parse the timestamp formats used by Felicity without guessing a zone."""
    text = clean_text(value)
    if text is None:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None
