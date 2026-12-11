from riskminer import db, demo


def test_restore_snapshot_and_protect_existing(tmp_path):
    path = tmp_path / "d.sqlite"
    r = demo.restore(path)
    assert r["restored"] and r["contracts"] > 500
    again = demo.restore(path)
    assert not again["restored"] and "--force" in again["reason"]
    con = db.connect(path)  # schemat zgodny z bieżącym kodem
    assert con.execute("SELECT COUNT(*) FROM backtest_run").fetchone()[0] >= 1
