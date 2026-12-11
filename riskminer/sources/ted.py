"""Drugie źródło publiczne: TED (Dziennik Urzędowy UE), API v3, bez klucza.

Zapytanie eksperckie po CPV sektora, kraju zamawiającego i dacie publikacji.
Pobieramy ogłoszenia o zamówieniu (cn-*), o udzieleniu (can-*) i o modyfikacji umowy (can-modif).
Wynik każdego zapytania trafia do pamięci podręcznej, a samo zapytanie do logu operacji.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Iterator

from riskminer.sources.bzp import USER_AGENT, SourceUnavailable

API_URL = "https://api.ted.europa.eu/v3/notices/search"
FIELDS = ["publication-number", "notice-type", "buyer-name", "organisation-identifier-buyer", "notice-title",
          "publication-date", "classification-cpv", "contract-conclusion-date", "winner-name",
          "place-of-performance", "total-value"]
PAGE_LIMIT = 100
MAX_PAGES = 20

LogFn = Callable[[dict], None]


def build_query(cpv: list[str], date_from: str, date_to: str, country: str = "POL") -> str:
    """Daty w formacie RRRRMMDD."""
    return (f"classification-cpv IN ({' '.join(cpv)}) AND buyer-country={country} "
            f"AND publication-date>={date_from} AND publication-date<={date_to}")


def _post(body: dict, timeout: int = 60, retries: int = 3) -> dict:
    data = json.dumps(body).encode()
    req = urllib.request.Request(API_URL, data=data, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    last: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as err:
            last = err
            if err.code == 400:
                break
            time.sleep(5 * (attempt + 1))
        except Exception as err:  # sieć bywa niestabilna
            last = err
            time.sleep(2 * (attempt + 1))
    raise SourceUnavailable(f"TED API nie odpowiada: {body.get('query')}") from last


def search(query: str, cache_dir: Path, log: LogFn) -> Iterator[dict]:
    """Wszystkie ogłoszenia pasujące do zapytania (stronicowanie, pamięć podręczna na stronę)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(query.encode()).hexdigest()[:12]
    for page in range(1, MAX_PAGES + 1):
        path = cache_dir / f"TED_{key}_p{page}.json.gz"
        if path.exists():
            data = json.loads(gzip.decompress(path.read_bytes()))
            log({"op": "query", "source": "ted", "query": query, "page": page, "cache": True,
                 "count": len(data.get("notices", []))})
        else:
            data = _post({"query": query, "fields": FIELDS, "limit": PAGE_LIMIT, "page": page})
            path.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False).encode()))
            log({"op": "query", "source": "ted", "query": query, "page": page, "cache": False,
                 "count": len(data.get("notices", [])), "total": data.get("totalNoticeCount")})
        notices = data.get("notices", [])
        yield from notices
        if len(notices) < PAGE_LIMIT:
            return


def polish_title(n: dict) -> str:
    """Tytuł po polsku bez przedrostka „Polska – Roboty budowlane – ”."""
    t = (n.get("notice-title") or {}).get("pol") or ""
    parts = t.split(" – ", 2)
    return parts[2] if len(parts) == 3 else t


def buyer_nip(n: dict) -> str | None:
    """Pierwszy identyfikator zamawiającego, który wygląda na NIP (10 cyfr)."""
    for raw in n.get("organisation-identifier-buyer") or []:
        if "regon" in str(raw).lower():
            continue
        digits = re.sub(r"\D", "", str(raw))
        if len(digits) == 10:
            return digits
    return None


def first(n: dict, field: str) -> str | None:
    v = n.get(field)
    if isinstance(v, dict):
        v = v.get("pol") or next(iter(v.values()), None)
    if isinstance(v, list):
        v = v[0] if v else None
    return str(v) if v is not None else None


def notice_url(number: str) -> str:
    return f"https://ted.europa.eu/pl/notice/-/detail/{number}"
