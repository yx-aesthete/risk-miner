"""Parser treści ogłoszeń BZP (htmlBody) do pól z numerem punktu.

Ogłoszenie BZP ma stały układ „N.N.) Etykieta: wartość”. Trzymamy każde pole
razem z jego numerem, żeby każdy wniosek mógł wskazać punkt ogłoszenia jako fragment źródła.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

_FIELD_RE = re.compile(r"^\s*(\d+(?:\.\d+)+)\.?\)\s*(.*?):?\s*$")
_BZP_NO_RE = re.compile(r"\d{4}/BZP\s*\d{8}(?:/\d{2})?")


def html_to_lines(body: str) -> list[str]:
    text = re.sub(r"<style.*?</style>", "", body or "", flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", "\n", text)
    text = html.unescape(text).replace("\xa0", " ")
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


@dataclass(frozen=True)
class ParsedNotice:
    title: str
    fields: dict[str, tuple[str, str]] = field(default_factory=dict)  # numer -> (etykieta, wartość)

    def get(self, number: str) -> str | None:
        item = self.fields.get(number)
        return item[1] if item else None

    def quote(self, number: str) -> str | None:
        """Fragment źródła do pokazania jurorowi: „5.3.) Przyczyny …: treść”."""
        item = self.fields.get(number)
        return f"{number}.) {item[0]}: {item[1]}" if item else None


def parse_notice_html(body: str) -> ParsedNotice:
    lines = html_to_lines(body)
    fields: dict[str, tuple[str, str]] = {}
    current: str | None = None
    label = ""
    buf: list[str] = []

    def flush() -> None:
        if current and current not in fields:
            fields[current] = (label, " ".join(buf).strip())

    for ln in lines:
        m = _FIELD_RE.match(ln)
        if m:
            flush()
            current, label, buf = m.group(1), m.group(2).strip(), []
        elif ln.startswith("SEKCJA"):
            flush()
            current, buf = None, []
        elif current:
            buf.append(ln)
    flush()
    title = lines[0] if lines else ""
    return ParsedNotice(title=title, fields=fields)


def parse_amount(value: str | None) -> float | None:
    if not value:
        return None
    m = re.search(r"-?\d[\d\s]*(?:[.,]\d+)?", value)
    if not m:
        return None
    try:
        return float(m.group(0).replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def parse_yes_no(value: str | None) -> bool | None:
    if not value:
        return None
    v = value.strip().lower()
    if v.startswith("tak"):
        return True
    if v.startswith("nie"):
        return False
    return None


def bzp_numbers(value: str | None) -> list[str]:
    """Znormalizowane numery ogłoszeń BZP: '2024/BZP 00270146' (bez sufiksu wersji)."""
    out = []
    for raw in _BZP_NO_RE.findall(value or ""):
        year, rest = raw.split("/BZP")
        out.append(f"{year}/BZP {rest.strip()[:8]}")
    return out


def performing_facts(p: ParsedNotice) -> dict:
    """Ogłoszenie o wykonaniu umowy: wartość umowy, wypłata, termin, zmiany."""
    return {
        "contract_date": p.get("4.1"),
        "duration_text": p.get("4.2"),
        "contractor_name": p.get("4.3.1"),
        "contractor_nip": p.get("4.3.2"),
        "contract_value": parse_amount(p.get("4.4")),
        "prior_notice": (bzp_numbers(p.get("3.2.1")) or [None])[0],
        "result_notice": (bzp_numbers(p.get("4.5")) or [None])[0],
        "eu_funded": parse_yes_no(p.get("3.3")),
        "executed": parse_yes_no(p.get("5.1")),
        "completion_date": p.get("5.2"),
        "on_time": parse_yes_no(p.get("5.3")),
        "changes_count": parse_amount(p.get("5.4.1")),
        "paid_value": parse_amount(p.get("5.5")),
        "description": p.get("3.8"),
    }


def agreement_update_facts(p: ParsedNotice) -> dict:
    """Ogłoszenie o zmianie umowy: data, podstawa, przyczyna, opis, wartość zmiany."""
    return {
        "contract_date": p.get("4.1"),
        "contractor_name": p.get("4.3.1"),
        "contractor_nip": p.get("4.3.2"),
        "contract_value": parse_amount(p.get("4.4")),
        "result_notice": (bzp_numbers(p.get("4.5")) or [None])[0],
        "change_date": p.get("5.1"),
        "legal_basis": p.get("5.2"),
        "reason": p.get("5.3"),
        "change_description": p.get("5.4"),
        "change_value": parse_amount(p.get("5.5.1")),
        "price_increase": parse_yes_no(p.get("5.5.3")),
        "previous_changes": bzp_numbers(p.get("5.7")),
    }
