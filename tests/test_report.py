from riskminer import report


def test_report_has_sections_kinds_and_escapes():
    res = {"analysis_id": 7, "features": {"values": {"value_pln": 6e6, "duration_months": 10}},
           "forecast": {"delay_share": {"late": 8, "n": 20, "pct": 40.0}, "uncertainty": "próba umiarkowana",
                        "cost_delta_pct": {"n": 20, "p10": -0.1, "p50": 0.5, "p90": 8.4}},
           "plan": {"risk": {"p_late_pct": 62.0, "base_rate_pct": 32.0, "n": 2600, "basis": "regresja",
                             "drivers": [{"label": "szybkie tempo", "effect": 0.4}]},
                    "schedule": {"months_p50": 15, "months_p25": 12, "months_p75": 19, "n": 672, "value_band": [3e6, 12e6],
                                 "suggested_months": 17, "plan_months": 10, "verdict": "plan krótszy",
                                 "late_shorter": {"pct": 52.2, "late": 71, "n": 136},
                                 "late_longer": {"pct": 43.3, "late": 232, "n": 536}},
                    "cost": {"recommendation": "rezerwa 5%"}},
           "flags": [], "clauses": [{"kind": "calc", "text": "Termin <17> mies.", "basis": "n = 136"}],
           "similar": [], "document": None}
    html = report.build("Kanalizacja & przepompownie", res)
    assert "Analiza planowanej inwestycji" in html and "Harmonogram" in html and "Propozycje zapisów umownych" in html
    assert "obliczenie" in html and "dane źródłowe" in html
    assert "&lt;17&gt;" in html and "Kanalizacja &amp; przepompownie" in html  # bez wstrzyknięcia HTML
    assert "62,0%" in html and "17 mies." in html
