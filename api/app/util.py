"""Small helpers with no service dependencies."""

from __future__ import annotations

from datetime import datetime, timezone
from xml.sax.saxutils import escape


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def xml_attr(value: str) -> str:
    return escape(str(value), {'"': "&quot;", "'": "&apos;"})


def mask_number(value: str | None) -> str | None:
    """Mask long digit strings in admin responses. Extensions stay visible."""
    if value is None:
        return None
    digits = value[1:] if value.startswith("+") else value
    if digits.isdigit() and len(digits) >= 7:
        prefix = value[: 3 if not value.startswith("+") else 4]
        return prefix + "****" + value[-2:]
    return value


def epoch_to_iso(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        number = int(raw)
    except ValueError:
        return None
    if number <= 0:
        return None
    if number > 10_000_000_000_000:  # microseconds
        number //= 1_000_000
    elif number > 10_000_000_000:  # milliseconds
        number //= 1_000
    return datetime.fromtimestamp(number, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
