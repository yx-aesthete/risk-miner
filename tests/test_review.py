import json
from pathlib import Path

import pytest

from riskminer import db, ingest, review, risk

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "t.sqlite")
    risk.load_catalog(c, ROOT / "config/catalog/wodkan_start.json", "wodkan")
    ingest.ingest_notice(c, json.loads((FIX / "bzp_agreement_update.json").read_text(encoding="utf-8")))
    risk.analyze_all(c)
    return c


def test_correct_event_logs_history(con):
    ev = con.execute("SELECT id FROM risk_event LIMIT 1").fetchone()[0]
    row = review.decide(con, "risk_event", ev, "correct", "ekspert A", {"category_code": "DOKUMENTACJA"}, "to błąd projektu")
    assert row["status"] == "corrected" and row["category_code"] == "DOKUMENTACJA"
    h = review.history(con, "risk_event", ev)
    assert h[0]["reviewer"] == "ekspert A" and json.loads(h[0]["new_json"])["category_code"] == "DOKUMENTACJA"


def test_rejects_unknown_fields_and_empty_reviewer(con):
    ev = con.execute("SELECT id FROM risk_event LIMIT 1").fetchone()[0]
    with pytest.raises(ValueError):
        review.decide(con, "risk_event", ev, "correct", "ekspert", {"evidence_quote": "zmyślone"})
    with pytest.raises(ValueError):
        review.decide(con, "risk_event", ev, "approve", " ")


def test_model_category_needs_approval(con):
    review.propose_category(con, "NOWA", "Nowa", "opis", "słowo", "zalecenie", "wodkan", origin="model")
    assert con.execute("SELECT status FROM risk_category WHERE code='NOWA'").fetchone()[0] == "proposed"
