from riskminer.sector import is_core

CPV_ROAD = "45000000-7 (Roboty budowlane),45233120-6 (drogi),45231300-8 (wodociągi)"
CPV_WATER_MAIN = "45231300-8 (wodociągi),45233120-6 (drogi)"


def test_sector_relevance_rules():
    assert is_core("Budowa kanalizacji sanitarnej w Piątku", CPV_ROAD, "wodkan")
    assert not is_core("Przebudowa drogi gminnej ul. Bukowa", CPV_ROAD, "wodkan")  # CPV wod-kan tylko poboczny
    assert is_core("Zadanie inwestycyjne nr 4 w Gminie X", CPV_WATER_MAIN, "wodkan")  # główny CPV sektora
    assert not is_core("Budowa Szkoły Podstawowej w Stadłach", CPV_WATER_MAIN, "wodkan")
    assert not is_core("Utrzymanie separatorów oraz kanalizacji deszczowej", CPV_ROAD, "wodkan")
    assert not is_core("Budowa dróg gminnych ul. Turkusowa wraz z kanalizacją deszczową", CPV_ROAD, "wodkan")
    assert is_core("Budowa sieci wodociągowej w ulicach Cisowej i Kasztanowej", CPV_ROAD, "wodkan")
    assert not is_core("Wykonanie drenażu, kanalizacji deszczowej oraz izolacji ścian fundamentowych budynku PSP", CPV_ROAD, "wodkan")


def test_second_sector_is_config_only(tmp_path, monkeypatch):
    from riskminer import config, db, risk
    assert is_core("Przebudowa drogi gminnej ul. Bukowa", CPV_ROAD, "drogi")
    assert not is_core("Budowa kanalizacji sanitarnej w Piątku", "45231300-8", "drogi")
    monkeypatch.setenv("RISKMINER_SECTOR", "drogi")
    monkeypatch.delenv("RISKMINER_DB", raising=False)
    cfg = config.load_config()
    assert cfg["data"]["sector"] == "drogi" and cfg["data"]["db_path"].endswith("riskminer-drogi.sqlite")
    con = db.connect(tmp_path / "d.sqlite")
    n = risk.load_catalog(con, config.CONFIG_DIR / "catalog" / "drogi_start.json", "drogi")
    assert n == 12
    hits = risk.classify_text("Konieczność usunięcia kolizji z siecią gazową i zmiany organizacji ruchu.",
                              risk._categories(con))
    assert {"KOLIZJE_SIECI", "ORGANIZACJA_RUCHU"} <= {h["code"] for h in hits}
