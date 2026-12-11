"""Zasilanie z TED i łączenie ogłoszeń TED z postępowaniami z BZP.

Ogłoszenie TED nie ma numeru BZP ani OCID, więc łączymy je z postępowaniem po NIP zamawiającego
(identyfikator) i dopiero potem po treści tytułu. Gdy nic nie pasuje, ogłoszenie zakłada własne
postępowanie `ted:<numer>`. Każde powiązanie dostaje metodę, pewność i czytelną podstawę.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

from riskminer import db
from riskminer.analysis import stems
from riskminer.projects import _overlap, idf_from
from riskminer.sources import ted

SAME_PROC_MIN = 0.5   # zgodny NIP + co najmniej połowa ważonej treści tytułu = to samo postępowanie


def _best_procedure(con: sqlite3.Connection, nip: str | None, title: str, idf: dict) -> tuple[int, float, str] | None:
    if not nip:
        return None
    best = None
    for p in con.execute("SELECT id, title FROM procedure WHERE buyer_nip=?", (nip,)).fetchall():
        sim, common = _overlap(stems(title), stems(p["title"] or ""), idf)
        if sim >= SAME_PROC_MIN and (best is None or sim > best[1]):
            best = (p["id"], sim, ", ".join(common[:6]))
    return best


def ingest_ted_notice(con: sqlite3.Connection, n: dict, idf: dict) -> dict:
    number = n["publication-number"]
    src = db.upsert_source(con, "ted", number, ted.notice_url(number))
    title = ted.polish_title(n)
    nip = ted.buyer_nip(n)
    match = _best_procedure(con, nip, title, idf)
    if match:
        proc_id = match[0]
    else:
        proc_id = db.upsert(con, "procedure", ("ocid",), {
            "ocid": f"ted:{number}", "title": title, "buyer_name": ted.first(n, "buyer-name"),
            "buyer_nip": nip, "buyer_city": None, "cpv": ted.first(n, "classification-cpv"), "source_id": src})
    notice_id = db.upsert(con, "notice", ("number",), {
        "number": f"TED {number}", "procedure_id": proc_id, "notice_type": f"TED:{n.get('notice-type')}",
        "published": (n.get("publication-date") or "")[:10], "url": ted.notice_url(number),
        "raw_json": None, "source_id": src})
    if match:
        conf = round(min(0.95, 0.6 + 0.35 * match[1]), 3)
        db.upsert(con, "link", ("from_kind", "from_id", "to_kind", "to_id"), {
            "from_kind": "notice", "from_id": notice_id, "to_kind": "procedure", "to_id": proc_id,
            "method": "id:nip+treść", "confidence": conf,
            "basis": f"TED {number}: NIP zamawiającego {nip} zgodny; zgodność tytułu {match[1]:.0%} ({match[2]})"})
    return {"number": number, "matched": bool(match)}


def run(con: sqlite3.Connection, sector: dict, start: dt.date, end: dt.date, cache_dir: Path) -> dict:
    def log(entry: dict) -> None:
        db.log_op(con, "ted", "query", entry)
        con.commit()  # krótka transakcja na czas oczekiwania na sieć

    query = ted.build_query(sector["cpv_prefixes"], start.strftime("%Y%m%d"), end.strftime("%Y%m%d"))
    idf = idf_from([r[0] or "" for r in con.execute("SELECT title FROM procedure")])
    stats = {"seen": 0, "matched_existing": 0, "new_procedures": 0}
    for n in ted.search(query, cache_dir, log):
        stats["seen"] += 1
        res = ingest_ted_notice(con, n, idf)
        stats["matched_existing" if res["matched"] else "new_procedures"] += 1
    db.log_op(con, "ted", "ingest_run", {"from": start.isoformat(), "to": end.isoformat(), "stats": stats})
    con.commit()
    return stats
