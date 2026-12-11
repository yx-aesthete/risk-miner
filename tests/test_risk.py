import json
from pathlib import Path

from riskminer import db, ingest, risk

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).parent / "fixtures"


def _con(tmp_path):
    con = db.connect(tmp_path / "t.sqlite")
    risk.load_catalog(con, ROOT / "config/catalog/wodkan_start.json", "wodkan")
    return con


def test_classify_text_gives_category_and_quote():
    cats = [{"code": "ROB_DODATKOWE", "keywords": "robót dodatkowych", "mitigations": "x"}]
    out = risk.classify_text("Wstęp. Konieczność wykonania robót dodatkowych na odcinku A. Koniec.", cats)
    assert out[0]["code"] == "ROB_DODATKOWE"
    assert out[0]["quote"] == "Konieczność wykonania robót dodatkowych na odcinku A."


def test_reanalysis_keeps_expert_decisions(tmp_path):
    con = _con(tmp_path)
    n = json.loads((FIX / "bzp_agreement_update.json").read_text(encoding="utf-8"))
    ingest.ingest_notice(con, n)
    risk.analyze_all(con)
    ev = con.execute("SELECT id, category_code FROM risk_event").fetchall()
    assert any(e["category_code"] == "ROB_DODATKOWE" for e in ev)
    first = ev[0]
    con.execute("UPDATE risk_event SET status='rejected' WHERE id=?", (first["id"],))
    risk.analyze_all(con)
    statuses = [r[0] for r in con.execute("SELECT status FROM risk_event WHERE category_code=?",
                                          (first["category_code"],))]
    assert "rejected" in statuses
    assert len(con.execute("SELECT * FROM risk_event").fetchall()) == len(ev)


def test_catalog_refresh_keeps_expert_edits(tmp_path):
    from riskminer import db, review, risk
    from riskminer.config import CONFIG_DIR
    con = db.connect(tmp_path / "t.sqlite")
    path = CONFIG_DIR / "catalog" / "wodkan_start.json"
    risk.load_catalog(con, path, "wodkan")
    review.decide(con, "risk_category", "POGODA", "edit", "MM", {"keywords": "tylko-ekspert"})
    con.execute("UPDATE risk_category SET keywords='stare' WHERE code='TERMIN'")
    risk.load_catalog(con, path, "wodkan")
    kw = dict(con.execute("SELECT code, keywords FROM risk_category").fetchall())
    assert kw["POGODA"] == "tylko-ekspert"          # edycja eksperta zostaje
    assert kw["TERMIN"] != "stare"                   # startowa kategoria odświeżona z pliku
    hits = {h["code"] for h in risk.classify_text(
        "Utrudnienia w realizacji dostaw materiałów i urządzeń spowodowane opóźnieniami w ich produkcji.", risk._categories(con))}
    assert "DOSTAWY" in hits
