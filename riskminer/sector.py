"""Czy postępowanie jest inwestycją sektora, czy tylko ma jego kod CPV jako poboczny.

BZP podaje kody CPV dodatkowe szeroko: przebudowa drogi czy szkoły często ma kod robót kanalizacyjnych.
Inwestycja sektora = słowo z `core_keywords` w tytule albo główny (pierwszy niebudowlany ogólny) kod CPV
z `cpv_prefixes`. Słowa i kody są w pliku sektora (config/sectors/*.json), ekspert zmienia je bez kodu.
Funkcja jest rejestrowana w SQLite jako `in_sector(title, cpv)`, więc filtr działa w każdym zapytaniu.
"""
from __future__ import annotations

import json
import re
import sqlite3
from functools import lru_cache

from riskminer.config import CONFIG_DIR, load_config

GENERAL = ("45000000", "45200000", "45100000", "45300000")  # ogólne kody robót budowlanych


def _rx(words: list[str]) -> re.Pattern | None:
    return re.compile("|".join(re.escape(k) for k in words), re.I) if words else None


def _rules(code: str) -> tuple:
    path = CONFIG_DIR / "sectors" / f"{code}.json"
    return _rules_at(code, path.stat().st_mtime)  # zmiana pliku sektora działa bez restartu


@lru_cache(maxsize=8)
def _rules_at(code: str, mtime: float) -> tuple:
    sec = json.loads((CONFIG_DIR / "sectors" / f"{code}.json").read_text(encoding="utf-8"))
    return (_rx(sec.get("core_keywords") or []), tuple(sec.get("cpv_prefixes") or []),
            _rx(sec.get("exclude_keywords") or []), _rx(sec.get("building_keywords") or []),
            _rx(sec.get("context_keywords") or []), _rx(sec.get("strong_keywords") or []))


def is_core(title: str | None, cpv: str | None, code: str | None = None) -> bool:
    """Słowo sektora w tytule → tak (chyba że to utrzymanie, nie inwestycja); bez słowa: główny CPV
    sektora i tytuł, który nie mówi o budynku."""
    pattern, prefixes, exclude, building, context, strong = _rules(code or load_config()["data"]["sector"])
    if pattern is None:
        return True  # sektor bez słów kluczowych: bez zawężania
    t = title or ""
    if exclude is not None and exclude.search(t):
        return False
    if pattern.search(t):
        # tytuł o innym obiekcie (np. drodze) ze słabym słowem sektora (kanalizacja deszczowa): wymagaj mocnego
        if context is not None and strong is not None and context.search(t) and not strong.search(t):
            return False
        return True
    if building is not None and building.search(t):
        return False
    codes = [c for c in re.findall(r"\d{8}", cpv or "") if not c.startswith(GENERAL)]
    return bool(codes) and codes[0].startswith(prefixes)


def register(con: sqlite3.Connection) -> None:
    code = load_config()["data"]["sector"]  # raz na połączenie, nie na każdy wiersz (parsowanie TOML)
    con.create_function("in_sector", 2, lambda t, c: int(is_core(t, c, code)), deterministic=True)
