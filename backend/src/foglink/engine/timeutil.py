"""Time helpers. India has no daylight saving, so IST is a fixed offset and needs no tz database."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def parse_iso(text: str) -> datetime:
    """Parse an ISO 8601 time. A time without an offset is taken as IST, the contract's default zone.

    Also accepts AeroDataBox's "2026-12-18 07:10+05:30" and "2026-12-18 01:40Z" forms.
    """
    cleaned = text.strip().replace(" ", "T", 1)
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    value = datetime.fromisoformat(cleaned)
    if value.tzinfo is None:
        value = value.replace(tzinfo=IST)
    return value


def to_ist_iso(value: datetime) -> str:
    """Render in IST with an explicit +05:30 offset, to the minute."""
    return value.astimezone(IST).replace(second=0, microsecond=0).isoformat()


def ist_hhmm(value: datetime) -> str:
    return value.astimezone(IST).strftime("%H:%M")


def ist_date(value: datetime) -> str:
    """ "18 Dec" style date in IST."""
    return value.astimezone(IST).strftime("%d %b").lstrip("0")


def ist_hour(value: datetime) -> int:
    return value.astimezone(IST).hour


def minutes_between(start: datetime, end: datetime) -> int:
    """Whole minutes from start to end (negative when end is earlier), truncated toward zero."""
    return int((end - start).total_seconds() // 60) if end >= start else -int((start - end).total_seconds() // 60)


def floor_hour(value: datetime) -> datetime:
    return value.replace(minute=0, second=0, microsecond=0)


def utc_now() -> datetime:
    return datetime.now(UTC)
