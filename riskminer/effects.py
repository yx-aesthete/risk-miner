"""Skutek czasowy zmiany umowy: o ile dni przedłużono termin, z metodą wyliczenia.

Kolejność (od najpewniejszej):
1. „o 60 dni”, „o 3 miesiące”, „o 2 tygodnie” → wprost,
2. „z 16 miesięcy na 20 miesięcy” → różnica okresów,
3. „z 30.09.2024 r. na 31.12.2024 r.” / „z dnia … do dnia …” → różnica dat,
4. jedna nowa data („do dnia 30.05.2025”) → różnica wobec planowanego końca umowy (podpisanie + planowany czas).
Wynik poza 1–1000 dni odrzucamy (najpewniej inna data w tekście).
"""
from __future__ import annotations

import datetime as dt
import re

from riskminer.signing import planned_months

MAX_DAYS = 1000
# zmiana terminu musi być nazwana wprost; samo słowo „termin” (np. „w terminie”) nie wystarcza
_TERM = re.compile(r"przedłuż|wydłuż|prolong|zmian\w*\s+(?:\w+\s+){0,2}termin|nowy termin|termin\w*(?:\s+\w+){0,3}\s+(?:zostaje|do dnia|na dzień)", re.I)
_SHORTEN = re.compile(r"skróc", re.I)
_UNIT = r"(dni|dzień|dnia|tydzień|tygodni\w*|miesi\w*|mies\.|rok|lata|lat)"
# „o N jednostek” tylko w tym samym zdaniu co słowo o terminie (nie „kara wzrasta o 10 dni”)
_BY = re.compile(r"(?:przedłuż|wydłuż|prolong|termin)\w*[^.;]{0,80}?\bo\s+(\d{1,4})\s*" + _UNIT, re.I)
_PERIODS = re.compile(r"z\s+(\d{1,3})\s*" + _UNIT + r"\s+na\s+(\d{1,3})\s*" + _UNIT, re.I)
_DATE = r"(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})"
_FROM_TO = re.compile(r"z\s+(?:dnia\s+)?" + _DATE + r"\s*(?:r\.?)?\s*(?:na|do)\s+(?:dnia\s+)?" + _DATE, re.I)
_TO_DATE = re.compile(r"(?:do|na)\s+(?:dnia|dzień)?\s*" + _DATE, re.I)


def _unit_days(word: str) -> float:
    w = word.lower()
    if w.startswith(("dni", "dzie", "dnia")):
        return 1
    if w.startswith("tyg") or w.startswith("tydz"):
        return 7
    if w.startswith(("rok", "lat")):
        return 365
    return 30.4


def _date(d: str, m: str, y: str) -> dt.date | None:
    try:
        return dt.date(int(y), int(m), int(d))
    except ValueError:
        return None


def signed_on(signed_date: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat(signed_date[:10]) if signed_date else None
    except ValueError:
        return None


def planned_end(signed_date: str | None, duration_text: str | None) -> dt.date | None:
    months = planned_months(duration_text, signed_date)
    if not signed_date or not months:
        return None
    try:
        return dt.date.fromisoformat(signed_date[:10]) + dt.timedelta(days=round(months * 30.4))
    except ValueError:
        return None


def _ok(days: float) -> bool:
    return 0 < days <= MAX_DAYS


def extension_days(text: str | None, end: dt.date | None = None,
                   signed: dt.date | None = None) -> tuple[int, str] | None:
    """(dni przedłużenia, metoda) albo None, gdy z tekstu nie da się tego policzyć."""
    t = text or ""
    if not _TERM.search(t) or _SHORTEN.search(t):
        return None  # bez wyraźnej zmiany terminu albo skrócenie (nie przedłużenie)
    m = _BY.search(t)
    if m:
        days = int(m.group(1)) * _unit_days(m.group(2))
        if _ok(days):
            return round(days), f"„o {m.group(1)} {m.group(2)}”"
    m = _PERIODS.search(t)
    if m:
        a = int(m.group(1)) * _unit_days(m.group(2))
        b = int(m.group(3)) * _unit_days(m.group(4))
        if _ok(b - a):
            return round(b - a), f"„z {m.group(1)} {m.group(2)} na {m.group(3)} {m.group(4)}”"
    m = _FROM_TO.search(t)
    if m:
        d1, d2 = _date(*m.groups()[:3]), _date(*m.groups()[3:])
        if d1 and d2 and d1 != signed and _ok((d2 - d1).days):  # „umowy z dnia …” to data zawarcia
            return (d2 - d1).days, f"z {d1:%d.%m.%Y} na {d2:%d.%m.%Y}"
    if end:
        # tylko data wskazana jako nowy termin („do dnia …”, „na dzień …”), nie daty aneksów i pism
        dates = [d for d in (_date(*g) for g in _TO_DATE.findall(t)) if d]
        later = [d for d in dates if _ok((d - end).days)]
        if later:
            d = max(later)
            return (d - end).days, f"nowy termin {d:%d.%m.%Y} wobec planowanego {end:%d.%m.%Y}"
    return None
