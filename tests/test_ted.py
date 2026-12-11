import json
from pathlib import Path

from riskminer import db, ted_ingest
from riskminer.sources import ted

NOTICES = json.loads((Path(__file__).parent / "fixtures" / "ted_notices.json").read_text(encoding="utf-8"))


def test_fields():
    aq = next(n for n in NOTICES if n["publication-number"] == "1741-2025")
    assert ted.buyer_nip(aq) == "7770003274"
    assert ted.polish_title(aq).startswith("Budowa sieci kanalizacji sanitarnej w ul. Szymanowskiego")
    gddkia = next(n for n in NOTICES if n["publication-number"] == "1436-2025")
    assert ted.buyer_nip(gddkia) is None  # REGON nie jest NIP-em
    assert "classification-cpv IN (45231300 45232400)" in ted.build_query(["45231300", "45232400"], "20250101", "20250131")


def test_links_to_existing_procedure_by_nip_and_title(tmp_path):
    con = db.connect(tmp_path / "t.sqlite")
    src = db.upsert_source(con, "bzp", "x", None)
    con.execute("INSERT INTO procedure(ocid,title,buyer_nip,source_id) VALUES (?,?,?,?)",
                ("ocds-1", "Budowa sieci kanalizacji sanitarnej w ul. Szymanowskiego w Luboniu", "7770003274", src))
    con.execute("INSERT INTO procedure(ocid,title,buyer_nip,source_id) VALUES (?,?,?,?)",
                ("ocds-2", "Przebudowa ul. Polnej w Luboniu", "7770003274", src))
    idf = {}
    res = [ted_ingest.ingest_ted_notice(con, n, idf) for n in NOTICES]
    assert sum(r["matched"] for r in res) == 1
    link = con.execute("SELECT l.method, l.confidence, p.ocid FROM link l JOIN procedure p ON p.id=l.to_id").fetchone()
    assert link["method"] == "id:nip+treść" and link["ocid"] == "ocds-1" and 0.6 < link["confidence"] <= 0.95
    assert con.execute("SELECT COUNT(*) FROM procedure WHERE ocid LIKE 'ted:%'").fetchone()[0] == 4
