from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = Path(__file__).resolve().parent.parent / "app.py"


@pytest.fixture(autouse=True)
def db_copy(tmp_path, monkeypatch):
    """Kopia bazy: test nie czeka na pobieranie w tle i niczego nie zapisuje w bazie roboczej."""
    import sqlite3
    real = APP.parent / "data" / "riskminer.sqlite"
    dst = tmp_path / "copy.sqlite"
    if real.exists():
        src = sqlite3.connect(f"file:{real}?mode=ro", uri=True, timeout=30)
        out = sqlite3.connect(dst)
        src.backup(out)
        out.close(); src.close()
    monkeypatch.setenv("RISKMINER_DB", str(dst))
    import streamlit as st
    st.cache_resource.clear()  # połączenie z bazą jest w pamięci podręcznej procesu: każdy test na własnej kopii


def test_app_renders_and_analyzes():
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception
    at.button[0].click().run()  # „Analizuj”
    assert not at.exception
    assert any("Prognoza" in s.value for s in at.subheader)


def test_proof_tab_runs_backtest():
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    btn = next(b for b in at.button if b.label == "Uruchom test na historii")
    btn.click().run()
    assert not at.exception


def test_expert_corrects_project_link(tmp_path):
    import os
    import sqlite3
    at = AppTest.from_file(str(APP), default_timeout=90).run()
    fix = [b for b in at.button if b.key and b.key.startswith("lc")]
    if not fix:
        pytest.skip("w bazie brak powiązań projektu z alternatywą")
    at.text_input[0].set_value("MM").run()
    fix = [b for b in at.button if b.key and b.key.startswith("lc")]
    link_id = int(fix[0].key[2:])
    fix[0].click().run()
    assert not at.exception
    con = sqlite3.connect(os.environ["RISKMINER_DB"])
    assert con.execute("SELECT status FROM link WHERE id=?", (link_id,)).fetchone()[0] == "rejected"
    notes = [r[0] for r in con.execute("SELECT note FROM review_log WHERE entity='link' ORDER BY id")]
    assert any("poprawione na powiązanie" in (n or "") for n in notes)
    assert any("poprawka powiązania" in (n or "") for n in notes)
