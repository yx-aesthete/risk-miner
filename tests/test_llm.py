from riskminer import llm


def test_validate_rejects_invented_quotes_and_unknown_categories():
    text = "Konieczność przebudowy kolizji z siecią gazową średniego ciśnienia na odcinku A."
    codes = {"DOKUMENTACJA", "WARUNKI_GRUNT"}
    ok = llm.validate({"category": "DOKUMENTACJA", "quote": "kolizji z siecią gazową", "why": "kolizja"}, text, codes)
    assert ok["code"] == "DOKUMENTACJA"
    assert llm.validate({"category": "DOKUMENTACJA", "quote": "brak inwentaryzacji sieci", "why": ""}, text, codes) is None
    assert llm.validate({"category": "POGODA", "quote": "kolizji z siecią gazową", "why": ""}, text, codes) is None


def test_classify_stores_model_events(tmp_path, monkeypatch):
    from riskminer import db, risk
    from riskminer.config import CONFIG_DIR
    con = db.connect(tmp_path / "t.sqlite")
    risk.load_catalog(con, CONFIG_DIR / "catalog" / "wodkan_start.json", "wodkan")
    src = db.upsert_source(con, "bzp", "s", None)
    con.execute("INSERT INTO procedure(id, ocid, title) VALUES (1,'o','Budowa kanalizacji sanitarnej')")
    con.execute("INSERT INTO contract(id, procedure_id, contract_key) VALUES (1,1,'k')")
    con.execute("INSERT INTO notice(id, number, procedure_id, notice_type, source_id) VALUES (1,'N1',1,'AgreementUpdateNotice',?)", (src,))
    con.execute("INSERT INTO contract_change(contract_id, notice_id, reason, source_id) VALUES (1,1,?,?)",
                ("Odnalezienie niewybuchów w wykopie na odcinku A.", src))
    con.commit()
    monkeypatch.setattr(llm, "ask", lambda *a, **k: {"category": "WARUNKI_GRUNT", "quote": "niewybuchów w wykopie", "why": "x"})
    stats = llm.classify(con, "http://x", "m", 10)
    assert stats["accepted"] == 1
    ev = con.execute("SELECT method, status, confidence FROM risk_event WHERE category_code='WARUNKI_GRUNT'").fetchone()
    assert tuple(ev) == ("model", "proposed", llm.CONFIDENCE)
    assert llm.classify(con, "http://x", "m", 10)["asked"] == 0  # ponownie nie pyta o tę samą zmianę
