from riskminer import plan_check


def _cases(n=60):
    out = []
    for i in range(n):
        late = i % 2
        out.append({"id": i, "value": 2e6, "duration_text": "3 miesiące" if late else "15 miesięcy",
                    "signed_date": "2024-01-01", "title": "Budowa kanalizacji", "cpv": "45231300-8",
                    "buyer_nip": str(1000000000 + i), "buyer_name": "Gmina", "eu_funded": 0, "on_time": 1 - late})
    return out


def test_short_schedule_is_flagged_and_longer_time_suggested():
    plan = plan_check.plan_features("kanalizacja 2 mln zł, 3 miesiące", {"value_pln": 2e6, "duration_months": 3})
    sc = plan_check.schedule(_cases(), plan)
    assert sc["n"] == 60 and sc["late_shorter"]["pct"] == 100.0 and sc["late_longer"]["pct"] == 0.0
    assert sc["suggested_months"] == 15.0
    rk = plan_check.risk(_cases(), plan)
    assert rk["p_late_pct"] > 80


def test_cost_reserve_needs_sample():
    small = [{"cost_delta": 1.0, "suspect": 0}] * 3
    assert "za mało" in plan_check.cost_reserve(small)["note"]
    many = [{"cost_delta": float(i), "suspect": 0} for i in range(20)]
    r = plan_check.cost_reserve(many)
    assert r["n"] == 20 and r["p75"] >= 14 and "rezerwa" in r["recommendation"]


def test_clauses_from_numbers_and_catalog():
    plan = {"schedule": {"suggested_months": 15.0, "plan_months": 8, "late_shorter": {"pct": 62.0, "n": 71}},
            "risk": {"p_late_pct": 65.0, "base_rate_pct": 37.0}, "cost": {"p75": 1.0, "p90": 3.0, "n": 10}}
    flags = [{"category": "POGODA", "cases": 2, "n": 12, "recommendation": {
        "text": "Harmonogram z buforem; w umowie definicja niekorzystnych warunków atmosferycznych z progami."}}]
    out = plan_check.clauses(flags, plan)
    texts = " ".join(c["text"] for c in out)
    assert "15 miesięcy" in texts and "Kamienie milowe" in texts and "1–3%" in texts
    assert out[-1]["kind"] == "source" and out[-1]["text"].startswith("W umowie definicja")
    assert all(c["basis"] for c in out)
