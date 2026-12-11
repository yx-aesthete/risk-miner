import json
from pathlib import Path

from riskminer import db, enrich, ingest

FIX = Path(__file__).parent / "fixtures"


def test_link_verified_by_ocid_and_nip(tmp_path):
    con = db.connect(tmp_path / "t.sqlite")
    perf = json.loads((FIX / "bzp_contract_performing.json").read_text(encoding="utf-8"))
    ingest.ingest_notice(con, perf)
    # ogłoszenie o zamówieniu, na które wskazuje pkt 3.2.1: ten sam OCID i NIP zamawiającego
    prior = {**perf, "noticeType": "ContractNotice", "noticeNumber": "2024/BZP 00270146/01",
             "bzpNumber": "2024/BZP 00270146", "htmlBody": ""}
    ingest.ingest_notice(con, prior)
    assert enrich.link_existing(con) == 1
    link = con.execute("SELECT confidence, basis FROM link").fetchone()
    assert link["confidence"] == 1.0 and "pkt 3.2.1" in link["basis"]
    assert enrich.link_report(con)["poprawne (OCID i NIP zgodne)"] == 1
