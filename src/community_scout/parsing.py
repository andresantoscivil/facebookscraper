"""Helpers that turn loose text from search results and scrapers into typed values."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, unquote, urlparse

from community_scout.models import Privacy

_GROUP_PATH = re.compile(r"^/groups/([^/?#]+)", re.IGNORECASE)
_NOT_GROUPS = {"feed", "discover", "joins", "search", "create", "categories", "your_groups"}

_COUNT = re.compile(
    r"(\d{1,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?)\s*([km]|thousand|million)?\+?\s*"
    r"(?:total\s+)?members?\b",
    re.IGNORECASE,
)
_POSTS = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(k)?\+?\s*posts?\s*(?:a|per|/)\s*(day|week|month)",
    re.IGNORECASE,
)


def _is_facebook_host(host: str) -> bool:
    if not host:
        return False
    if host in {"facebook.com", "fb.com"} or host.endswith(".facebook.com"):
        return True
    return host.endswith(".fb.com") or host == "m.facebook.com"


def parse_group_url(url: str) -> tuple[str, str] | None:
    """Return (key, canonical_url) for a facebook.com group link, or None for other links."""
    raw = url.strip()
    if not raw:
        return None
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    if host.endswith("l.facebook.com") and parsed.path == "/l.php":
        target = parse_qs(parsed.query).get("u", [None])[0]
        if target:
            return parse_group_url(unquote(target))
    if not _is_facebook_host(host):
        return None
    match = _GROUP_PATH.match(parsed.path)
    if not match:
        return None
    slug = match.group(1)
    if slug.lower() in _NOT_GROUPS:
        return None
    key = slug.lower()
    return key, f"https://www.facebook.com/groups/{slug}/"


def parse_number(raw: str, suffix: str | None = None) -> int:
    if suffix:
        text = raw.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:[,.]\d{3})+", raw):
        text = raw.replace(",", "").replace(".", "")
    else:
        text = raw
    value = float(text)
    multiplier = {"k": 1_000, "thousand": 1_000, "m": 1_000_000, "million": 1_000_000}
    if suffix:
        value *= multiplier[suffix.lower()]
    return round(value)


def parse_member_count(text: str | None) -> int | None:
    """'45K members', '1.2M members', '12,345 total members' -> int."""
    if not text:
        return None
    match = _COUNT.search(text)
    if not match:
        return None
    return parse_number(match.group(1), match.group(2))


def parse_posts_per_day(text: str | None) -> float | None:
    """'10+ posts a day', '3 posts a week', '1.2K posts a month' -> posts per day."""
    if not text:
        return None
    match = _POSTS.search(text)
    if not match:
        return None
    value = float(match.group(1).replace(",", ""))
    if match.group(2):
        value *= 1_000
    period = match.group(3).lower()
    divisor = {"day": 1, "week": 7, "month": 30}[period]
    return round(value / divisor, 3)


def parse_privacy(text: str | None) -> Privacy:
    if not text:
        return "unknown"
    lowered = text.lower()
    if "private" in lowered:
        return "private"
    if "public" in lowered:
        return "public"
    return "unknown"


def clean_title(title: str) -> str:
    """Strip the ' | Facebook' suffix search engines add to group titles."""
    return re.sub(r"\s*[|\-\u2013]\s*Facebook\s*$", "", title.strip(), flags=re.IGNORECASE)


def to_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return int(value)
    if isinstance(value, str):
        digits = re.sub(r"[^\d]", "", value)
        return int(digits) if digits else None
    return None


def to_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", ""))
        except ValueError:
            return None
    return None
