from riskminer import db, review, risk
from riskminer.config import CONFIG_DIR


def _seed(con):
    risk.load_catalog(con, CONFIG_DIR / "catalog" / "wodkan_start.json", "wodkan")
    src = db.upsert_source(con, "bzp", "s", None)
    for i, reason in enumerate(["Odnalezienie niewybuchów z okresu II wojny światowej w wykopie na odcinku A.",
                                "Odnalezienie niewybuchów z okresu II wojny światowej w wykopie na odcinku B."], start=1):
        con.execute("INSERT INTO procedure(id, ocid, title) VALUES (?,?,?)", (i, f"o{i}", "Budowa kanalizacji"))
        con.execute("INSERT INTO contract(id, procedure_id, contract_key) VALUES (?,?,?)", (i, i, f"k{i}"))
        con.execute("INSERT INTO notice(id, number, procedure_id, notice_type, source_id) VALUES (?,?,?,?,?)",
                    (i, f"N{i}", i, "AgreementUpdateNotice", src))
        con.execute("INSERT INTO contract_change(contract_id, notice_id, reason, source_id) VALUES (?,?,?,?)",
                    (i, i, reason, src))
    con.commit()


def test_expert_exemplar_is_reused_for_similar_text(tmp_path):
    con = db.connect(tmp_path / "t.sqlite")
    _seed(con)
    risk.analyze_all(con)
    before = {r[0] for r in con.execute("SELECT category_code FROM risk_event WHERE contract_id=2")}
    assert "WARUNKI_GRUNT" not in before  # katalog sam nie łapie „niewybuchów”
    # ekspert dodaje zdarzenie do umowy 1 i oznacza je jako wzorcowe
    con.execute("""INSERT INTO risk_event(id, contract_id, category_code, evidence_quote, evidence_ref, method, status)
                   VALUES (900, 1, 'WARUNKI_GRUNT', 'Odnalezienie niewybuchów z okresu II wojny światowej w wykopie na odcinku A.',
                   'N1 pkt 5.3', 'expert', 'approved')""")
    review.decide(con, "risk_event", 900, "mark_exemplary", "MM")
    risk.analyze_all(con)
    ev = con.execute("SELECT cause, status FROM risk_event WHERE contract_id=2 AND category_code='WARUNKI_GRUNT'").fetchone()
    assert ev is not None and "wzorca eksperta (zdarzenie #900)" in ev[0] and ev[1] == "proposed"
