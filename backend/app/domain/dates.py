"""Deterministic delivery-date resolution.

The LLM only *extracts* the delivery wish as text ("el viernes", "Friday", "mañana", "2026-12-01");
this module turns it into a calendar date relative to an injectable "today". Models are bad at
calendar arithmetic and the result decides what gets shipped, so it is code, not a prompt.

Rules:
- weekday names (EN/ES, accents optional) -> the next occurrence strictly AFTER today
  (today is Wednesday: "Wednesday" -> +7 days);
- today/hoy -> today, tomorrow/mañana -> +1, day after tomorrow/pasado mañana -> +2;
- explicit dates: ISO ("2026-12-01"), "27 de noviembre [de 2026]", "November 27[, 2026]", "27 nov";
  without a year -> the next occurrence on or after today;
- anything else, or several different dates in one text -> None (the caller adds a warning).
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from datetime import date, timedelta

Clock = Callable[[], date]


def system_today() -> date:
    return date.today()


_WEEKDAYS: dict[str, int] = {
    "monday": 0, "lunes": 0,
    "tuesday": 1, "martes": 1,
    "wednesday": 2, "miercoles": 2,
    "thursday": 3, "jueves": 3,
    "friday": 4, "viernes": 4,
    "saturday": 5, "sabado": 5,
    "sunday": 6, "domingo": 6,
}
_MONTHS: dict[str, int] = {
    "january": 1, "jan": 1, "enero": 1, "ene": 1,
    "february": 2, "feb": 2, "febrero": 2,
    "march": 3, "mar": 3, "marzo": 3,
    "april": 4, "apr": 4, "abril": 4, "abr": 4,
    "may": 5, "mayo": 5,
    "june": 6, "jun": 6, "junio": 6,
    "july": 7, "jul": 7, "julio": 7,
    "august": 8, "aug": 8, "agosto": 8, "ago": 8,
    "september": 9, "sep": 9, "sept": 9, "septiembre": 9, "setiembre": 9,
    "october": 10, "oct": 10, "octubre": 10,
    "november": 11, "nov": 11, "noviembre": 11,
    "december": 12, "dec": 12, "diciembre": 12, "dic": 12,
}
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
# "27 de noviembre de 2026", "27 nov", "27th of November, 2026"
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:de\s+|of\s+)?({_MONTH_RE})\b(?:\s*(?:de\s+|,\s*)?(\d{{4}}))?")
# "November 27, 2026", "nov 27th"
_MONTH_DAY = re.compile(rf"\b({_MONTH_RE})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:\s*,?\s*(\d{{4}}))?")


def _fold(text: str) -> str:
    s = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in s if not unicodedata.combining(c))


def next_weekday(today: date, weekday: int) -> date:
    """Next occurrence of `weekday` strictly after `today` (1..7 days ahead)."""
    return today + timedelta(days=(weekday - today.weekday() - 1) % 7 + 1)


def _build(year: int | None, month: int, day: int, today: date) -> date | None:
    if year is not None:
        try:
            return date(year, month, day)
        except ValueError:
            return None
    for y in range(today.year, today.year + 5):  # covers 29 Feb (next leap year within 4 years)
        try:
            d = date(y, month, day)
        except ValueError:
            continue
        if d >= today:
            return d
    return None


def resolve_delivery(text: str | None, today: date) -> date | None:
    """Resolve a delivery wish to a date, or None when it cannot be resolved unambiguously."""
    if text is None or not text.strip():
        return None
    s = _fold(text)
    found: set[date] = set()

    for m in _ISO.finditer(s):
        d = _build(int(m.group(1)), int(m.group(2)), int(m.group(3)), today)
        if d is None:
            return None
        found.add(d)
    s_rest = _ISO.sub(" ", s)
    for m in _DAY_MONTH.finditer(s_rest):
        d = _build(int(m.group(3)) if m.group(3) else None, _MONTHS[m.group(2)], int(m.group(1)), today)
        if d is None:
            return None
        found.add(d)
    s_rest = _DAY_MONTH.sub(" ", s_rest)
    for m in _MONTH_DAY.finditer(s_rest):
        d = _build(int(m.group(3)) if m.group(3) else None, _MONTHS[m.group(1)], int(m.group(2)), today)
        if d is None:
            return None
        found.add(d)
    s_rest = _MONTH_DAY.sub(" ", s_rest)

    if re.search(r"\bpasado\s+manana\b|\bday\s+after\s+tomorrow\b", s_rest):
        found.add(today + timedelta(days=2))
        s_rest = re.sub(r"\bpasado\s+manana\b|\bday\s+after\s+tomorrow\b", " ", s_rest)
    for word in re.findall(r"[a-z]+", s_rest):
        if word in _WEEKDAYS:
            found.add(next_weekday(today, _WEEKDAYS[word]))
        elif word in ("today", "hoy"):
            found.add(today)
        elif word in ("tomorrow", "manana"):
            found.add(today + timedelta(days=1))
    return next(iter(found)) if len(found) == 1 else None
