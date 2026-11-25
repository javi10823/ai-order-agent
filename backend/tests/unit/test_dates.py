from __future__ import annotations

from datetime import date

import pytest

from app.domain.dates import next_weekday, resolve_delivery

WED = date(2026, 11, 25)  # frozen "today": a Wednesday
assert WED.weekday() == 2


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("el viernes", date(2026, 11, 27)),
        ("para el viernes", date(2026, 11, 27)),
        ("Friday", date(2026, 11, 27)),
        ("by next Friday please", date(2026, 11, 27)),
        ("el VIERNES", date(2026, 11, 27)),
        ("el lunes", date(2026, 11, 30)),
        ("Monday", date(2026, 11, 30)),
        ("el miércoles", date(2026, 12, 2)),  # accent; same weekday as today -> strictly after, +7
        ("el miercoles", date(2026, 12, 2)),  # no accent
        ("Wednesday", date(2026, 12, 2)),
        ("el sábado", date(2026, 11, 28)),
        ("el sabado", date(2026, 11, 28)),
        ("el domingo", date(2026, 11, 29)),
        ("Thursday", date(2026, 11, 26)),
        ("el martes", date(2026, 12, 1)),
        ("el jueves", date(2026, 11, 26)),
    ],
)
def test_weekdays_resolve_to_next_occurrence_strictly_after_today(text, expected):
    assert resolve_delivery(text, WED) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("today", WED),
        ("hoy", WED),
        ("Hoy mismo", WED),
        ("tomorrow", date(2026, 11, 26)),
        ("mañana", date(2026, 11, 26)),
        ("manana", date(2026, 11, 26)),
        ("para MAÑANA", date(2026, 11, 26)),
        ("pasado mañana", date(2026, 11, 27)),
        ("the day after tomorrow", date(2026, 11, 27)),
    ],
)
def test_relative_days(text, expected):
    assert resolve_delivery(text, WED) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-12-01", date(2026, 12, 1)),
        ("deliver on 2026-12-24 please", date(2026, 12, 24)),
        ("27 de noviembre", date(2026, 11, 27)),
        ("el 3 de diciembre de 2026", date(2026, 12, 3)),
        ("November 30", date(2026, 11, 30)),
        ("Dec 1st, 2026", date(2026, 12, 1)),
        ("1 dic", date(2026, 12, 1)),
        ("25 de noviembre", WED),  # today itself is allowed for explicit dates
        ("10 de noviembre", date(2027, 11, 10)),  # no year and already past -> next year
        ("10 de noviembre de 2026", date(2026, 11, 10)),  # explicit year is respected even if past
    ],
)
def test_explicit_dates(text, expected):
    assert resolve_delivery(text, WED) == expected


@pytest.mark.parametrize(
    "text",
    [None, "", "   ", "cuando puedan", "asap", "next week", "la semana que viene", "2026-13-45", "31 de febrero",
     "el viernes o el lunes", "Friday or Monday", "mañana o hoy", "????"],
)
def test_unresolvable_or_ambiguous_returns_none(text):
    assert resolve_delivery(text, WED) is None


def test_result_depends_only_on_the_injected_clock():
    assert resolve_delivery("el viernes", date(2026, 11, 27)) == date(2026, 12, 4)  # Friday -> next Friday
    assert resolve_delivery("el viernes", date(2026, 11, 28)) == date(2026, 12, 4)
    assert resolve_delivery("mañana", date(2026, 12, 31)) == date(2027, 1, 1)
    assert resolve_delivery("29 de febrero", date(2027, 3, 1)) == date(2028, 2, 29)


def test_next_weekday_is_always_1_to_7_days_ahead():
    for offset in range(14):
        today = date(2026, 11, 25 + offset) if offset < 6 else date(2026, 12, offset - 5)
        for wd in range(7):
            d = next_weekday(today, wd)
            assert 1 <= (d - today).days <= 7 and d.weekday() == wd
