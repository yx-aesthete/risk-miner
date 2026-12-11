"""Wzbogacanie: pobranie ogłoszeń, na które wskazują zapisane ogłoszenia, i weryfikacja powiązań.

Powiązanie ogłoszenie → ogłoszenie po numerze BZP sprawdzamy dwoma niezależnymi identyfikatorami:
OCID postępowania i NIP zamawiającego (opis zadania pkt 5: „normalizować i weryfikować”).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from riskminer import db, ingest
from riskminer.sources import bzp


# Punkt ogłoszenia mówi, jakiego typu ogłoszenia szukamy (mniej zapytań do źródła).
POINT_TYPES = {
    "3.2.1": ("ContractNotice",),
    "4.5": ("TenderResultNotice",),
    "5.7": ("AgreementUpdateNotice",),
}


def _pending_refs(con: sqlite3.Connection, limit: int | None) -> list[sqlite3.Row]:
    # najpierw to, co najbardziej liczy się w łączeniu: inwestycje sektora i odwołanie do wyniku postępowania (4.5)
    sql = """SELECT r.id, r.notice_id, r.ref_number, r.point FROM notice_ref r
             JOIN notice src ON src.id=r.notice_id LEFT JOIN procedure p ON p.id=src.procedure_id
             WHERE NOT EXISTS (SELECT 1 FROM notice n WHERE substr(n.number,1,17)=r.ref_number)
             AND NOT EXISTS (SELECT 1 FROM ops_log o WHERE o.op='not_found' AND o.detail_json LIKE '%'||r.ref_number||'%')
             ORDER BY in_sector(p.title, p.cpv) DESC, r.point='4.5' DESC, r.id"""
    rows = con.execute(sql).fetchall()
    return rows if limit is None else rows[:limit]


def verify_link(con: sqlite3.Connection, from_notice: int, to_notice: int, point: str) -> dict:
    a = con.execute("SELECT n.number, p.ocid, p.buyer_nip FROM notice n JOIN procedure p ON p.id=n.procedure_id WHERE n.id=?",
                    (from_notice,)).fetchone()
    b = con.execute("SELECT n.number, p.ocid, p.buyer_nip FROM notice n JOIN procedure p ON p.id=n.procedure_id WHERE n.id=?",
                    (to_notice,)).fetchone()
    same_ocid = bool(a["ocid"]) and a["ocid"] == b["ocid"]
    same_nip = bool(a["buyer_nip"]) and a["buyer_nip"] == b["buyer_nip"]
    conf = 1.0 if same_ocid and same_nip else 0.6 if (same_ocid or same_nip) else 0.1
    basis = (f"{a['number']} pkt {point} wskazuje {b['number']}; OCID {'zgodny' if same_ocid else 'różny'}, "
             f"NIP zamawiającego {'zgodny' if same_nip else 'różny'}")
    row = {"from_kind": "notice", "from_id": from_notice, "to_kind": "notice", "to_id": to_notice,
           "method": "id:bzp", "confidence": conf, "basis": basis}
    db.upsert(con, "link", ("from_kind", "from_id", "to_kind", "to_id"), row)
    return row


def link_existing(con: sqlite3.Connection) -> int:
    """Powiązania dla odwołań, których cel już jest w bazie."""
    rows = con.execute("""SELECT r.notice_id, n.id AS target, r.point FROM notice_ref r
                          JOIN notice n ON substr(n.number,1,17)=r.ref_number""").fetchall()
    for r in rows:
        verify_link(con, r["notice_id"], r["target"], r["point"])
    con.commit()
    return len(rows)


def run(con: sqlite3.Connection, cache_dir: Path, limit: int | None = None) -> dict:
    def log(entry: dict) -> None:
        db.log_op(con, "bzp", entry.get("op", "query"), entry)
        con.commit()  # krótka transakcja na czas oczekiwania na sieć

    found = missing = errors = 0
    for r in _pending_refs(con, limit):
        try:
            n = bzp.fetch_by_number(r["ref_number"], cache_dir, log,
                                    POINT_TYPES.get(r["point"], bzp.NOTICE_TYPES))
        except bzp.SourceUnavailable as err:
            db.log_op(con, "bzp", "error", {"ref": r["ref_number"], "error": str(err)})
            errors += 1
            continue
        if n is None:
            db.log_op(con, "bzp", "not_found", {"ref": r["ref_number"], "from_notice": r["notice_id"], "point": r["point"]})
            missing += 1
        else:
            ingest.ingest_notice(con, n)
            found += 1
        con.commit()
    linked = link_existing(con)
    return {"found": found, "not_found": missing, "errors": errors, "links": linked}


def link_report(con: sqlite3.Connection) -> dict:
    """Raport z testu łączenia: poprawne / niepewne / błędne (opis zadania pkt 6)."""
    def bucket(sql: str) -> int:
        return con.execute(sql).fetchone()[0]
    return {
        "poprawne (OCID i NIP zgodne)": bucket("SELECT COUNT(*) FROM link WHERE method='id:bzp' AND confidence>=0.95"),
        "niepewne (zgodny jeden identyfikator)": bucket("SELECT COUNT(*) FROM link WHERE method='id:bzp' AND confidence>=0.5 AND confidence<0.95"),
        "błędne (brak zgodnego identyfikatora)": bucket("SELECT COUNT(*) FROM link WHERE method='id:bzp' AND confidence<0.5"),
        "TED → postępowanie (NIP + treść)": bucket("SELECT COUNT(*) FROM link WHERE method='id:nip+treść'"),
        "projekt → postępowanie (z pliku projektów)": bucket("SELECT COUNT(*) FROM link WHERE from_kind='project'"),
        "projekty bez powiązania": bucket("SELECT COUNT(*) FROM project p WHERE NOT EXISTS (SELECT 1 FROM link l WHERE l.from_kind='project' AND l.from_id=p.id)"),
        "nieodnalezione w BZP": bucket("SELECT COUNT(*) FROM ops_log WHERE op='not_found'"),
        "zatwierdzone przez eksperta": bucket("SELECT COUNT(*) FROM link WHERE status='approved'"),
        "odrzucone przez eksperta": bucket("SELECT COUNT(*) FROM link WHERE status='rejected'"),
    }
