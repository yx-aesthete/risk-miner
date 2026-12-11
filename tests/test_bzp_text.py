import json
from pathlib import Path

from riskminer.parse.bzp_text import (
    agreement_update_facts,
    bzp_numbers,
    parse_amount,
    parse_notice_html,
    performing_facts,
)

FIX = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_performing_notice_gives_cost_and_time_facts():
    p = parse_notice_html(_load("bzp_contract_performing.json")["htmlBody"])
    f = performing_facts(p)
    assert f["contract_value"] == 1225515.97
    assert f["paid_value"] == 1225515.97
    assert f["on_time"] is True
    assert f["changes_count"] == 0
    assert f["prior_notice"] == "2024/BZP 00270146"
    assert f["result_notice"] == "2024/BZP 00367122"
    assert f["contractor_nip"] == "7393964507"
    assert p.quote("5.3").startswith("5.3.) Czy umowę wykonano w pierwotnie określonym terminie")


def test_agreement_update_gives_reason_and_value():
    f = agreement_update_facts(parse_notice_html(_load("bzp_agreement_update.json")["htmlBody"]))
    assert f["change_value"] == 78284.06
    assert f["price_increase"] is True
    assert "art. 455" in f["legal_basis"]
    assert "robót dodatkowych" in f["reason"]
    assert len(f["previous_changes"]) == 14


def test_helpers():
    assert parse_amount(" 1 225 515,97 PLN") == 1225515.97
    assert parse_amount(None) is None
    assert bzp_numbers("2022/BZP 00524920/01, 2023/BZP 00209635/01") == [
        "2022/BZP 00524920", "2023/BZP 00209635"]
