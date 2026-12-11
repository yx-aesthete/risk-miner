import datetime as dt

from riskminer.sources import bzp


def test_locate_day_binary_search(monkeypatch):
    # dzień d roku 2024 ma numery od 1000*d; niedziele bez ogłoszeń
    def fake_first(day, log):
        if day.weekday() == 6:
            return None
        return 1000 * day.timetuple().tm_yday

    monkeypatch.setattr(bzp, "_first_number_on", fake_first)
    target_day = dt.date(2024, 4, 3)
    assert bzp.locate_day(f"2024/BZP {1000 * target_day.timetuple().tm_yday + 345:08d}") == target_day
    assert bzp.locate_day("2024/BZP 00001001") == dt.date(2024, 1, 1)
