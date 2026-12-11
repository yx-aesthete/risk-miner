"""Pobieranie ogłoszeń z publicznego API e-Zamówień (BZP).

Stronicowanie: parametr SearchAfter = objectId ostatniego rekordu strony.
Filtr po NIP w API jest ignorowany (sprawdzone 21.11.2026), więc pobieramy
po dniach publikacji i filtrujemy lokalnie. Każdy dzień trafia do pamięci
podręcznej, a każde zapytanie do logu operacji (identyfikowalność, pkt 5 opisu).
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Iterator

try:  # zaufanie z magazynu certyfikatów systemu (sieci z własnym CA)
    import truststore

    truststore.inject_into_ssl()
except ImportError:  # pragma: no cover
    pass

API_URL = "https://ezamowienia.gov.pl/mo-board/api/v1/notice"
NOTICE_TYPES = (
    "ContractNotice",  # ogłoszenie o zamówieniu
    "TenderResultNotice",  # ogłoszenie o wyniku postępowania
    "AgreementUpdateNotice",  # ogłoszenie o zmianie umowy
    "ContractPerformingNotice",  # ogłoszenie o wykonaniu umowy
)
PAGE_SIZE = 500
USER_AGENT = "RiskMiner-prototyp/0.1"

LogFn = Callable[[dict], None]


MIN_INTERVAL_S = 0.8  # grzeczny odstęp między zapytaniami: serwer odpowiada 403 przy serii
_last_call = [0.0]


class SourceUnavailable(RuntimeError):
    """Źródło nie odpowiada albo czasowo blokuje zapytania."""


def _get_json(params: dict, timeout: int = 60, retries: int = 4) -> list[dict]:
    url = f"{API_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last_err: Exception | None = None
    for attempt in range(retries):
        wait = MIN_INTERVAL_S - (time.monotonic() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as err:
            last_err = err
            if err.code == 400:  # błędne zapytanie: ponawianie nic nie da
                break
            time.sleep(15 * (attempt + 1) if err.code in (403, 429) else 2 * (attempt + 1))
        except Exception as err:  # sieć bywa niestabilna, ponawiamy
            last_err = err
            time.sleep(2 * (attempt + 1))
    raise SourceUnavailable(f"BZP API nie odpowiada: {url}") from last_err


def fetch_day(notice_type: str, day: dt.date, log: LogFn | None = None) -> list[dict]:
    """Wszystkie ogłoszenia danego typu z jednego dnia publikacji."""
    if notice_type not in NOTICE_TYPES:
        raise ValueError(f"Nieznany typ ogłoszenia: {notice_type}")
    params = {
        "NoticeType": notice_type,
        "PublicationDateFrom": day.isoformat(),
        "PublicationDateTo": day.isoformat(),
        "PageSize": PAGE_SIZE,
    }
    out: list[dict] = []
    search_after: str | None = None
    while True:
        page_params = dict(params, **({"SearchAfter": search_after} if search_after else {}))
        page = _get_json(page_params)
        if log:
            log({"source": "bzp", "op": "query", "params": page_params,
                 "count": len(page), "at": dt.datetime.now().isoformat(timespec="seconds")})
        out.extend(page)
        if len(page) < PAGE_SIZE:
            return out
        search_after = page[-1]["objectId"]


def fetch_range(notice_type: str, start: dt.date, end: dt.date, cache_dir: Path,
                log: LogFn | None = None) -> Iterator[dict]:
    """Ogłoszenia z zakresu dat, z pamięcią podręczną per dzień (ponowne uruchomienie nie pyta API drugi raz)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    day = start
    today = dt.date.today()
    while day <= end:
        path = cache_dir / f"{notice_type}_{day.isoformat()}.json.gz"
        if path.exists():
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                notices = json.load(fh)
        else:
            notices = fetch_day(notice_type, day, log)
            if day < today:  # dzień bieżący może się jeszcze zmienić, nie zapisujemy
                with gzip.open(path, "wt", encoding="utf-8") as fh:
                    json.dump(notices, fh, ensure_ascii=False)
        yield from notices
        day += dt.timedelta(days=1)


def notice_url(notice: dict) -> str:
    """Publiczny link do ogłoszenia w wyszukiwarce e-Zamówień (do pokazania jurorowi)."""
    q = urllib.parse.quote(notice.get("bzpNumber") or notice.get("noticeNumber", ""))
    return f"https://ezamowienia.gov.pl/mo-client-board/bzp/list?SearchText={q}"


def _number_int(bzp_number: str) -> tuple[int, int]:
    year, rest = bzp_number.split("/BZP")
    return int(year), int(rest.strip()[:8])


_PROBES: dict[dt.date, int | None] = {}


def _first_number_on(day: dt.date, log: LogFn | None) -> int | None:
    """Najniższy numer ogłoszenia o zamówieniu opublikowanego danego dnia (None, gdy brak ogłoszeń)."""
    if day in _PROBES:
        return _PROBES[day]
    params = {"NoticeType": "ContractNotice", "PublicationDateFrom": day.isoformat(),
              "PublicationDateTo": day.isoformat(), "PageSize": 1}
    page = _get_json(params)
    if log:
        log({"source": "bzp", "op": "probe", "params": params, "count": len(page)})
    _PROBES[day] = _number_int(page[0]["bzpNumber"])[1] if page else None
    return _PROBES[day]


def locate_day(bzp_number: str, log: LogFn | None = None) -> dt.date:
    """Dzień publikacji ogłoszenia: wyszukiwanie binarne, bo numery BZP rosną w ciągu roku.

    API nie filtruje po numerze ogłoszenia (sprawdzone 21.11.2026), więc to jedyna droga
    do pobrania ogłoszenia po identyfikatorze bez przeglądania całego roku.
    """
    year, target = _number_int(bzp_number)
    lo, hi = dt.date(year, 1, 1), min(dt.date(year, 12, 31), dt.date.today())
    while lo < hi:
        mid = lo + dt.timedelta(days=(hi - lo).days // 2 + 1)  # szukamy ostatniego dnia z pierwszym numerem <= target
        probe, first = mid, None
        while probe <= hi and first is None:  # dni bez ogłoszeń (święta) przeskakujemy
            first = _first_number_on(probe, log)
            if first is None:
                probe += dt.timedelta(days=1)
        if first is not None and first <= target:
            lo = probe
        else:
            hi = mid - dt.timedelta(days=1)
    return lo


def fetch_by_number(bzp_number: str, cache_dir: Path, log: LogFn | None = None,
                    types: tuple[str, ...] = NOTICE_TYPES) -> dict | None:
    """Ogłoszenie po numerze BZP (np. '2024/BZP 00270146'), z pamięcią podręczną dni."""
    want = bzp_number.strip()[:17]
    day = locate_day(want, log)
    for delta in (0, 1, -1):  # ogłoszenie mogło trafić na granicę dni
        d = day + dt.timedelta(days=delta)
        for t in types:
            for n in fetch_range(t, d, d, cache_dir, log):
                if (n.get("bzpNumber") or "").startswith(want):
                    return n
    return None
