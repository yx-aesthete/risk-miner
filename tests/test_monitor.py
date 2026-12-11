from riskminer import db, monitor, risk
from riskminer.config import CONFIG_DIR


def test_alerts_only_for_contracts_in_progress_and_once(tmp_path):
    con = db.connect(tmp_path / "t.sqlite")
    risk.load_catalog(con, CONFIG_DIR / "catalog" / "wodkan_start.json", "wodkan")
    src = db.upsert_source(con, "bzp", "s", None)
    for i in (1, 2):
        con.execute("INSERT INTO procedure(id, ocid, title) VALUES (?,?,?)", (i, f"o{i}", "Budowa kanalizacji sanitarnej"))
        con.execute("INSERT INTO contract(id, procedure_id, contract_key, value) VALUES (?,?,?,?)", (i, i, f"k{i}", 1e6))
        con.execute("INSERT INTO notice(id, number, procedure_id, notice_type, published, source_id) VALUES (?,?,?,?,?,?)",
                    (i, f"2025/BZP {i}", i, "AgreementUpdateNotice", "2025-07-01", src))
        con.execute("""INSERT INTO contract_change(contract_id, notice_id, reason, value, price_increase, source_id)
                       VALUES (?,?,?,?,?,?)""", (i, i, "Wydłużenie terminu realizacji z powodu robót dodatkowych", 80000, 1, src))
    # umowa 2 jest już zakończona (ma fakt z pkt 5.3): bez alertu
    con.execute("INSERT INTO cost_time(contract_id, metric, value_num, kind, basis, source_id) VALUES (2,'on_time',0,'source','5.3',?)", (src,))
    con.commit()
    alerts = monitor.scan(con)
    assert [a["contract_id"] for a in alerts] == [1]
    assert alerts[0]["severity"] == "wysoka" and "+8.0% wartości umowy" in alerts[0]["summary"]
    assert monitor.scan(con) == []  # ponowne uruchomienie nie dubluje
