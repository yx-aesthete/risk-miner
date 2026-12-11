from riskminer import backtest, db


def _seed(con, n=30):
    src = db.upsert_source(con, "bzp", "s", None)
    for i in range(n):
        late = i % 2  # „wodociąg” zawsze po terminie, „przepompownia” zawsze w terminie
        title = f"Budowa wodociągu etap {i}" if late else f"Remont przepompowni ścieków nr {i}"
        sid = db.upsert_source(con, "bzp", f"N{i}", None)
        con.execute("INSERT INTO procedure(id, ocid, title, buyer_nip, source_id) VALUES (?,?,?,?,?)",
                    (i + 1, f"o{i}", title, f"{1000000000 + i}", src))
        con.execute("INSERT INTO contract(id, procedure_id, contract_key, value, duration_text, signed_date, source_id) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (i + 1, i + 1, f"k{i}", 1e6, "2 miesiące" if late else "24 miesiące", "2024-01-01", src))
        con.execute("INSERT INTO notice(number, procedure_id, notice_type, published, source_id) VALUES (?,?,?,?,?)",
                    (f"N{i}", i + 1, "ContractPerformingNotice", f"2025-01-{i + 1:02d}", sid))
        con.execute("INSERT INTO cost_time(contract_id, metric, value_num, kind, basis, source_id) VALUES (?,?,?,?,?,?)",
                    (i + 1, "on_time", 0 if late else 1, "source", "5.3", sid))
        con.execute("INSERT INTO cost_time(contract_id, metric, value_num, kind, basis, source_id) VALUES (?,?,?,?,?,?)",
                    (i + 1, "cost_delta_pct", 5.0 if late else 0.0, "calc", "wzór", sid))
    con.commit()


def test_separable_history_gives_high_auc(tmp_path):
    con = db.connect(tmp_path / "t.sqlite")
    _seed(con)
    m = backtest.run(con, "loo")["metrics"]
    assert m["n"] == 30 and m["late"] == 15
    assert m["auc_similar"] > 0.9  # podobne umowy rozdzielają po tytule
    assert m["auc"] > 0.9 and m["precision_pct"] == 100.0 and m["lift"] == 2.0
    assert con.execute("SELECT COUNT(*) FROM backtest_run").fetchone()[0] == 1


def test_time_mode_uses_only_outcomes_known_at_signing(tmp_path):
    import datetime as dt
    con = db.connect(tmp_path / "t.sqlite")
    src = db.upsert_source(con, "bzp", "s", None)
    day0 = dt.date(2024, 1, 1)
    n = 200
    for i in range(n):
        late = i % 2
        published = day0 + dt.timedelta(days=i)
        signed = published - dt.timedelta(days=40)  # wynik ogłoszony 40 dni po podpisaniu
        sid = db.upsert_source(con, "bzp", f"N{i}", None)
        title = f"Budowa wodociągu etap {i}" if late else f"Remont przepompowni ścieków nr {i}"
        con.execute("INSERT INTO procedure(id, ocid, title, buyer_nip, source_id) VALUES (?,?,?,?,?)",
                    (i + 1, f"o{i}", title, f"{1000000000 + i}", src))
        con.execute("INSERT INTO contract(id, procedure_id, contract_key, value, duration_text, signed_date, source_id) "
                    "VALUES (?,?,?,?,?,?,?)", (i + 1, i + 1, f"k{i}", 1e6, "2 miesiące" if late else "24 miesiące",
                                              signed.isoformat(), src))
        con.execute("INSERT INTO notice(number, procedure_id, notice_type, published, source_id) VALUES (?,?,?,?,?)",
                    (f"N{i}", i + 1, "ContractPerformingNotice", published.isoformat(), sid))
        con.execute("INSERT INTO cost_time(contract_id, metric, value_num, kind, basis, source_id) VALUES (?,?,?,?,?,?)",
                    (i + 1, "on_time", 0 if late else 1, "source", "5.3", sid))
    con.commit()
    res = backtest.run(con, "time", save=False)
    assert 0 < res["metrics"]["n"] < n  # wczesne umowy nie mają jeszcze dość znanych wyników
    pub = {i + 1: (day0 + dt.timedelta(days=i)).isoformat() for i in range(n)}
    signed = {i + 1: (day0 + dt.timedelta(days=i - 40)).isoformat() for i in range(n)}
    for r in res["cases"]:
        assert all(pub[g] < signed[r["contract_id"]] for g in r["group"])
    assert res["metrics"]["auc"] > 0.9


def test_too_small_sample_is_reported(tmp_path):
    con = db.connect(tmp_path / "t.sqlite")
    _seed(con, n=8)
    assert "za mało" in backtest.run(con, "loo")["error"]


def test_planned_months_parses_bzp_formats():
    from riskminer.signing import planned_months
    assert planned_months("24 miesiące", None) == 24
    assert abs(planned_months("215 dni", None) - 215 / 30.4) < 1e-9
    assert round(planned_months("do 2024-12-31", "2024-06-30")) == 6
    assert planned_months("", "2024-01-01") is None
    assert round(planned_months("od 2024-01-01 do 2024-12-31", "2023-12-06")) == 12  # od początku okresu, nie od podpisania
    assert round(planned_months("od 2024-08-12 do 2024-11-20", None), 1) == 3.3


def test_signing_model_learns_spending_rate(tmp_path):
    """Szybkie tempo wydatków → po terminie; model poza próbą rozpoznaje to bez tytułu."""
    from riskminer import signing
    cases = []
    for i in range(60):
        late = i % 2
        cases.append({"id": i, "value": 1e6, "duration_text": "2 miesiące" if late else "24 miesiące",
                      "signed_date": "2024-01-01", "title": "Budowa sieci", "cpv": "45231300-8",
                      "buyer_nip": str(1000000000 + i), "buyer_name": "Gmina", "eu_funded": 0, "on_time": 1 - late})
    preds = signing.out_of_fold(cases, "loo")
    assert len(preds) == 60
    from riskminer.backtest import auc
    assert auc([preds[c["id"]]["p"] for c in cases], [1 - c["on_time"] for c in cases]) > 0.95
    assert preds[1]["why"][0].startswith("szybkie tempo wydatków")


def test_single_class_history_is_reported_not_crashing(tmp_path):
    con = db.connect(tmp_path / "t.sqlite")
    _seed(con)
    con.execute("UPDATE cost_time SET value_num=0 WHERE metric='on_time'")  # wszystkie po terminie
    con.commit()
    assert "error" in backtest.run(con, "loo", save=False)
