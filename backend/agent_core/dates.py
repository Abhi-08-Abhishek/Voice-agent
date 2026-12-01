from __future__ import annotations

import re
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_ISO_DATE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DMY_DATE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b")
_TIME_12H = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", re.IGNORECASE)
_TIME_24H = re.compile(r"\b(\d{1,2}):(\d{2})\b")


def validate_timezone(value: str) -> str:
    value = value.strip()
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Use a valid IANA timezone name") from exc
    return value


def parse_appointment_datetime(
    raw: str,
    timezone_name: str,
    *,
    now: datetime | None = None,
    duration_minutes: int = 30,
) -> tuple[datetime, datetime]:
    """Require an explicit valid date and time; return UTC appointment bounds."""
    tz = ZoneInfo(timezone_name)
    reference = now or datetime.now(UTC)
    if reference.tzinfo is None or not 1 <= duration_minutes <= 480:
        raise ValueError("An aware reference time and valid duration are required")
    text = raw.strip()
    start = None
    if re.search(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", text):
        with suppress(ValueError):
            start = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if start is None:
        if match := _ISO_DATE.search(text):
            year, month, day = map(int, match.groups())
            target = datetime(year, month, day).date()
        elif match := _DMY_DATE.search(text):
            day, month, year = map(int, match.groups())
            target = datetime(year, month, day).date()
        else:
            lower = text.lower()
            if "day after tomorrow" in lower:
                offset = 2
            elif "tomorrow" in lower:
                offset = 1
            elif re.search(r"\btoday\b", lower):
                offset = 0
            else:
                raise ValueError("Please provide an exact date and time")
            target = (reference.astimezone(tz) + timedelta(days=offset)).date()
        if match := _TIME_12H.search(text):
            hour = int(match[1])
            minute = int(match[2] or 0)
            if not 1 <= hour <= 12 or not 0 <= minute <= 59:
                raise ValueError("Invalid appointment time")
            hour = hour % 12 + (12 if match[3].lower() == "pm" else 0)
        elif match := _TIME_24H.search(text):
            hour, minute = map(int, match.groups())
        else:
            raise ValueError("Please provide an exact appointment time")
        start = datetime(target.year, target.month, target.day, hour, minute)
    if start.tzinfo is None:
        wall_time = start
        start = wall_time.replace(tzinfo=tz)
        if start.astimezone(UTC).astimezone(tz).replace(tzinfo=None) != wall_time:
            raise ValueError("That local time does not exist because the clock changes")
        if start.utcoffset() != wall_time.replace(tzinfo=tz, fold=1).utcoffset():
            raise ValueError("That local time is ambiguous; provide a UTC offset")
    start = start.astimezone(UTC)
    if start <= reference:
        raise ValueError("The appointment must be in the future")
    return start, start + timedelta(minutes=duration_minutes)
