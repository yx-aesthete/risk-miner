import datetime as dt

from riskminer.effects import extension_days, planned_end


def test_extension_forms():
    assert extension_days("Zmiana terminu zakończenia o 30 dni")[0] == 30
    assert extension_days("Zmiana terminu realizacji zadania z 16 miesięcy na 20 miesięcy.")[0] == round(4 * 30.4)
    assert extension_days("Zmiana terminu z 30.09.2024 r. na 31.12.2024 r.")[0] == 92
    end = planned_end("2024-01-01", "6 miesięcy")
    d, how = extension_days("Termin wykonania zadania zostaje wydłużony do dnia 31.07.2024 r.", end)
    assert 0 < d < 40 and "planowanego" in how
    assert extension_days("Zmiana kierownika budowy") is None  # bez mowy o terminie


def test_contract_date_is_not_old_deadline():
    signed = dt.date(2024, 9, 17)
    end = planned_end("2024-09-17", "3 miesiące")
    d, how = extension_days("wniosek o przedłużenie terminu wykonania umowy z dnia 17.09.2024 r. do 31.03.2025 r.", end, signed)
    assert "planowanego" in how and d < 120


def test_review_findings_edge_cases():
    assert extension_days("Skrócenie terminu wykonania o 30 dni") is None
    assert extension_days("Zmiana kary umownej; kara umowna za zwłokę wzrasta o 10 dni") is None
    end = planned_end("2025-01-01", "2 miesiące")
    assert extension_days("Aneks z dnia 15.03.2025 r. zmiana terminu wykonania", end) is None
    d, how = extension_days("Przedłużenie terminu realizacji o 2 miesiące")
    assert d == round(2 * 30.4) and how == "„o 2 miesiące”"
    assert extension_days("Wydłużenie terminu o 1 rok")[0] == 365
    assert extension_days("Zmiana terminu realizacji z 2 miesięcy na 90 dni")[0] == round(90 - 2 * 30.4)
