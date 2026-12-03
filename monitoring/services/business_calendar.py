"""Business-day deadlines shared by record workflows (UTC at rest)."""

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo


@lru_cache(maxsize=32)
def french_national_holidays(year: int) -> frozenset[date]:
    """National calendar, excluding local exceptions and exceptional closures.

    Reference: https://www.service-public.gouv.fr/particuliers/vosdroits/F2405
    Gregorian Easter is calculated with the Meeus/Jones/Butcher algorithm.
    """
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    easter = date(year, (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1)
    fixed = {(1, 1), (5, 1), (5, 8), (7, 14), (8, 15), (11, 1), (11, 11), (12, 25)}
    return frozenset({date(year, month, day) for month, day in fixed}
                     | {easter + timedelta(days=offset) for offset in (1, 39, 50)})


def utc_datetime(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def business_deadline(sent_at: str, *, days: int, calendar: str, timezone_name: str = "Europe/Paris") -> datetime:
    if calendar not in {"weekdays", "fr_national"} or not 1 <= days <= 365:
        raise ValueError("Calendrier ou délai de suivi invalide.")
    current = utc_datetime(sent_at).astimezone(ZoneInfo(timezone_name))
    remaining = days
    while remaining:
        current += timedelta(days=1)
        if current.weekday() < 5 and (calendar == "weekdays" or current.date() not in french_national_holidays(current.year)):
            remaining -= 1
    return current.astimezone(timezone.utc)
