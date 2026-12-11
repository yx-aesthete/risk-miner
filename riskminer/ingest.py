"""Automatyczne zasilanie bazy z BZP: ogłoszenia → postępowania → umowy → zmiany → koszty i terminy.

Uruchomienie ponowne jest bezpieczne: rekordy mają klucze naturalne (numer ogłoszenia, OCID, klucz umowy).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
from pathlib import Path

from riskminer import db
from riskminer.parse.bzp_text import agreement_update_facts, parse_notice_html, performing_facts
from riskminer.sources import bzp

COMMIT_EVERY = 200
INGESTED_TYPES = ("AgreementUpdateNotice", "ContractPerformingNotice")


def load_sector(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def matches_sector(notice: dict, sector: dict) -> bool:
    """Roboty budowlane z kodem CPV sektora (główny albo dodatkowy)."""
    if notice.get("orderType") != "Works":
        return False
    codes = re.findall(r"\d{8}", notice.get("cpvCode") or "")
    return any(c.startswith(tuple(sector["cpv_prefixes"])) for c in codes)


def contract_key(result_notice: str | None, contract_date: str | None, contractor_nip: str | None,
                 fallback: str) -> str:
    """Klucz umowy wspólny dla ogłoszenia o zmianie i o wykonaniu tej samej umowy."""
    nip = re.sub(r"\D", "", contractor_nip or "")
    if result_notice and contract_date:
        return f"{result_notice}|{contract_date}|{nip}"
    return f"bez-wyniku|{fallback}"


def _procedure(con: sqlite3.Connection, n: dict, source_id: int) -> int:
    return db.upsert(con, "procedure", ("ocid",), {
        "ocid": n.get("tenderId") or f"bez-ocid:{n['bzpNumber']}",
        "title": (n.get("orderObject") or "").strip(),
        "buyer_name": n.get("organizationName"),
        "buyer_nip": n.get("organizationNationalId"),
        "buyer_city": n.get("organizationCity"),
        "cpv": n.get("cpvCode"),
        "source_id": source_id,
    })


def _notice(con: sqlite3.Connection, n: dict, proc_id: int, source_id: int) -> int:
    return db.upsert(con, "notice", ("number",), {
        "number": n["noticeNumber"],
        "procedure_id": proc_id,
        "notice_type": n["noticeType"],
        "published": (n.get("publicationDate") or "")[:10],
        "url": bzp.notice_url(n),
        "raw_json": None,
        "source_id": source_id,
    })


def _cost_time(con: sqlite3.Connection, contract_id: int, metric: str, num: float | None,
               text: str | None, kind: str, basis: str, source_id: int) -> None:
    if num is None and text is None:
        return
    db.upsert(con, "cost_time", ("contract_id", "metric"), {
        "contract_id": contract_id, "metric": metric, "value_num": num, "value_text": text,
        "kind": kind, "basis": basis, "source_id": source_id,
    })


def _refs(con: sqlite3.Connection, notice_id: int, pairs: list[tuple[str | None, str]]) -> None:
    for number, point in pairs:
        if number:
            con.execute("INSERT OR IGNORE INTO notice_ref(notice_id, ref_number, point) VALUES (?,?,?)",
                        (notice_id, number, point))


def ingest_performing(con: sqlite3.Connection, n: dict, proc_id: int, notice_id: int, source_id: int) -> int:
    f = performing_facts(parse_notice_html(n.get("htmlBody", "")))
    _refs(con, notice_id, [(f["prior_notice"], "3.2.1"), (f["result_notice"], "4.5")])
    key = contract_key(f["result_notice"], f["contract_date"], f["contractor_nip"], n["noticeNumber"])
    cid = db.upsert(con, "contract", ("contract_key",), {
        "contract_key": key, "procedure_id": proc_id, "description": f["description"],
        "contractor_name": f["contractor_name"], "contractor_nip": f["contractor_nip"],
        "signed_date": f["contract_date"], "duration_text": f["duration_text"],
        "value": f["contract_value"], "eu_funded": f["eu_funded"], "source_id": source_id,
    })
    ref = n["noticeNumber"]
    _cost_time(con, cid, "value_signed", f["contract_value"], None, "source", f"{ref} pkt 4.4", source_id)
    _cost_time(con, cid, "value_paid", f["paid_value"], None, "source", f"{ref} pkt 5.5", source_id)
    _cost_time(con, cid, "completion_date", None, f["completion_date"], "source", f"{ref} pkt 5.2", source_id)
    on_time = None if f["on_time"] is None else float(f["on_time"])
    _cost_time(con, cid, "on_time", on_time, None, "source", f"{ref} pkt 5.3", source_id)
    _cost_time(con, cid, "changes_count", f["changes_count"], None, "source", f"{ref} pkt 5.4.1", source_id)
    if f["contract_value"] and f["paid_value"] is not None:
        delta = round(100 * (f["paid_value"] - f["contract_value"]) / f["contract_value"], 2)
        _cost_time(con, cid, "cost_delta_pct", delta, None, "calc",
                   "(pkt 5.5 − pkt 4.4) / pkt 4.4 × 100", source_id)
    return cid


def ingest_update(con: sqlite3.Connection, n: dict, proc_id: int, notice_id: int, source_id: int) -> int:
    f = agreement_update_facts(parse_notice_html(n.get("htmlBody", "")))
    _refs(con, notice_id, [(f["result_notice"], "4.5")] + [(x, "5.7") for x in f["previous_changes"]])
    key = contract_key(f["result_notice"], f["contract_date"], f["contractor_nip"], n["noticeNumber"])
    cid = db.upsert(con, "contract", ("contract_key",), {
        "contract_key": key, "procedure_id": proc_id,
        "contractor_name": f["contractor_name"], "contractor_nip": f["contractor_nip"],
        "signed_date": f["contract_date"], "value": f["contract_value"], "source_id": source_id,
    })
    db.upsert(con, "contract_change", ("notice_id",), {
        "notice_id": notice_id, "contract_id": cid, "change_date": f["change_date"],
        "legal_basis": f["legal_basis"], "reason": f["reason"], "description": f["change_description"],
        "value": f["change_value"],
        "price_increase": None if f["price_increase"] is None else int(f["price_increase"]),
        "source_id": source_id,
    })
    return cid


def ingest_notice(con: sqlite3.Connection, n: dict) -> int:
    source_id = db.upsert_source(con, "bzp", n["noticeNumber"], bzp.notice_url(n))
    proc_id = _procedure(con, n, source_id)
    notice_id = _notice(con, n, proc_id, source_id)
    if n["noticeType"] == "ContractPerformingNotice":
        return ingest_performing(con, n, proc_id, notice_id, source_id)
    if n["noticeType"] == "AgreementUpdateNotice":
        return ingest_update(con, n, proc_id, notice_id, source_id)
    return notice_id  # ogłoszenie o zamówieniu / wyniku: postępowanie i ogłoszenie wystarczą


def run(con: sqlite3.Connection, sector: dict, start: dt.date, end: dt.date, cache_dir: Path) -> dict:
    stats = {t: {"seen": 0, "sector": 0} for t in INGESTED_TYPES}

    def log(entry: dict) -> None:
        db.log_op(con, "bzp", "query", entry)
        con.commit()  # nie trzymaj transakcji przez czas oczekiwania na sieć (UI zapisuje analizy w tym czasie)

    for ntype in INGESTED_TYPES:
        for n in bzp.fetch_range(ntype, start, end, cache_dir, log):
            stats[ntype]["seen"] += 1
            if matches_sector(n, sector):
                ingest_notice(con, n)
                stats[ntype]["sector"] += 1
            if stats[ntype]["seen"] % COMMIT_EVERY == 0:
                con.commit()  # krótkie transakcje: interfejs i inne polecenia nie czekają na koniec pobierania
        con.commit()
    db.log_op(con, "bzp", "ingest_run", {"from": start.isoformat(), "to": end.isoformat(), "stats": stats})
    con.commit()
    return stats
