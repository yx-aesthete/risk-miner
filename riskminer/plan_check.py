"""Ocena harmonogramu i kosztorysu planowanej inwestycji wobec zakończonych umów.

- Ryzyko opóźnienia z modelu z dnia podpisania (`signing`), z rozkładem na cechy.
- Harmonogram: planowany czas wobec umów o podobnej wartości (×/÷ 2), odsetek opóźnień dla planów
  krótszych i dłuższych, czas, przy którym tempo wydatków spada do mediany umów wykonanych w terminie.
- Kosztorys: rezerwa na zmiany z rozkładu Δ kosztu w grupie porównawczej (p75 i p90).
Wszystko to obliczenia (`calc`) z n; przy małej próbie wynik mówi to wprost.
"""
from __future__ import annotations

import re
import sqlite3
from statistics import median, quantiles

from riskminer import backtest, signing

VALUE_BAND = 2.0  # umowy o wartości od 1/2 do 2× planowanej
MIN_N = 8

_EU = re.compile(r"\bue\b|unij|feniks|fundusz|dofinansow|kpo\b", re.I)


def _pct(part: list[dict]) -> dict:
    late = sum(1 - int(c["on_time"]) for c in part)
    return {"late": late, "n": len(part), "pct": round(100 * late / len(part), 1) if part else None}


def plan_features(text: str, feats: dict) -> dict:
    return {
        "value": feats.get("value_pln"),
        "months": feats.get("duration_months"),
        "title": text,
        "cpv": None,
        "buyer_name": None,  # nieznany: model uzupełnia średnią, a nie zakłada gminy
        "eu_funded": 1 if _EU.search(text) else 0,
    }


def risk(cases: list[dict], plan: dict) -> dict | None:
    if len(cases) < 30 or not plan["value"]:
        return None
    model = signing.fit_all(cases)
    f = signing.features(plan)
    p = model.predict(f)
    base = sum(1 - int(c["on_time"]) for c in cases) / len(cases)
    return {"kind": "calc", "p_late_pct": round(100 * p, 1), "base_rate_pct": round(100 * base, 1), "n": len(cases),
            "drivers": [e for e in model.explain(f) if abs(e["effect"]) > 0.05],
            "basis": "regresja logistyczna na cechach z dnia podpisania, sprawdzona w teście na historii"}


def extensions(con: sqlite3.Connection, ids: list[int]) -> dict | None:
    """Przedłużenia terminu policzone z ogłoszeń o zmianie (największe na umowę) w grupie umów."""
    if not ids:
        return None
    marks = ",".join("?" for _ in ids)
    days = [r[0] for r in con.execute(f"""SELECT MAX(effect_days) FROM risk_event WHERE effect_days IS NOT NULL
                                          AND status<>'rejected' AND contract_id IN ({marks}) GROUP BY contract_id""", ids)]
    if len(days) < 5:
        return {"kind": "calc", "n": len(days), "note": "za mało umów z policzalnym przedłużeniem"}
    q = quantiles(days, n=10, method="inclusive")
    return {"kind": "calc", "n": len(days), "p50": round(q[4]), "p90": round(q[8]),
            "basis": "przedłużenia wyliczone z ogłoszeń o zmianie umowy (o N dni, z X na Y, nowy termin wobec planowanego)"}


def schedule(cases: list[dict], plan: dict) -> dict | None:
    v = plan["value"]
    if not v:
        return None
    peers = []
    for c in cases:
        m = signing.planned_months(c.get("duration_text"), c.get("signed_date"))
        if m and c["value"] and v / VALUE_BAND <= c["value"] <= v * VALUE_BAND:
            peers.append({**c, "months": m})
    if len(peers) < MIN_N:
        return {"kind": "calc", "n": len(peers), "note": "za mało umów o podobnej wartości z planowanym czasem"}
    months = sorted(p["months"] for p in peers)
    q = quantiles(months, n=4, method="inclusive")
    on_time_rates = [p["value"] / p["months"] for p in peers if p["on_time"] == 1]
    out = {"kind": "calc", "n": len(peers), "value_band": [round(v / VALUE_BAND), round(v * VALUE_BAND)],
           "months_p25": round(q[0], 1), "months_p50": round(q[1], 1), "months_p75": round(q[2], 1),
           "late_all": _pct(peers), "peer_ids": [p["id"] for p in peers]}
    if on_time_rates:
        out["suggested_months"] = round(v / median(on_time_rates), 1)
    pm = plan["months"]
    if pm:
        out["plan_months"] = pm
        out["late_shorter"] = _pct([p for p in peers if p["months"] <= pm])
        out["late_longer"] = _pct([p for p in peers if p["months"] > pm])
        out["verdict"] = ("plan krótszy niż u 3/4 podobnych umów: wysokie ryzyko opóźnienia" if pm < q[0] else
                          "plan w typowym zakresie" if pm <= q[2] else "plan dłuższy niż u 3/4 podobnych umów")
    return out


def cost_reserve(similar: list[dict]) -> dict | None:
    costs = [s["cost_delta"] for s in similar if s["cost_delta"] is not None and not s["suspect"]]
    if len(costs) < 5:
        return {"kind": "calc", "n": len(costs), "note": "za mało umów z kwotą wypłaconą w grupie porównawczej"}
    q = quantiles(costs, n=20, method="inclusive")
    return {"kind": "calc", "n": len(costs), "p75": round(q[14], 1), "p90": round(q[17], 1),
            "share_over": round(100 * sum(c > 0.5 for c in costs) / len(costs), 1),
            "recommendation": f"rezerwa na zmiany w kosztorysie: co najmniej {max(q[14], 0):.0f}% "
                              f"(p75 grupy), ostrożnie {max(q[17], 0):.0f}% (p90)"}


def check(con: sqlite3.Connection, text: str, feats: dict, similar: list[dict]) -> dict:
    cases = backtest.load_cases(con)
    plan = plan_features(text, feats)
    sc = schedule(cases, plan)
    if sc and sc.get("peer_ids"):
        sc["extensions"] = extensions(con, sc.pop("peer_ids"))
    return {"risk": risk(cases, plan), "schedule": sc, "cost": cost_reserve(similar)}


# zdanie od „w umowie” do kropki albo średnika; kropka po skrócie (np., tzw., itp.) nie kończy zdania
_CLAUSE = re.compile(r"w umowie(?:[^.;]|(?<=np)\.|(?<=tzw)\.|(?<=itp)\.)*", re.I)


def _p(v: float) -> str:
    return f"{v:.1f}%".replace(".", ",")


def clauses(flags: list[dict], plan: dict) -> list[dict]:
    """Propozycje zapisów umownych: z katalogu (dla flag z grupy) i z liczb (harmonogram, kosztorys)."""
    out = []
    sc, co, rk = plan.get("schedule") or {}, plan.get("cost") or {}, plan.get("risk") or {}
    if sc.get("suggested_months") and sc.get("plan_months") and sc["plan_months"] < sc["suggested_months"]:
        out.append({"kind": "calc", "text": f"Termin realizacji co najmniej {sc['suggested_months']:.0f} miesięcy "
                    f"(w projekcie: {sc['plan_months']} mies.) albo kamienie milowe z buforem na okres zimowy.",
                    "basis": f"umowy o podobnej wartości z planem ≤ {sc['plan_months']} mies.: po terminie "
                             f"{_p(sc['late_shorter']['pct'])} (n = {sc['late_shorter']['n']})"})
    if rk.get("p_late_pct") and rk["p_late_pct"] >= rk.get("base_rate_pct", 100) + 10:
        out.append({"kind": "calc", "text": "Kamienie milowe z karami za zwłokę i comiesięczny raport postępu "
                    "z harmonogramem rzeczowo-finansowym.",
                    "basis": f"ryzyko opóźnienia {rk['p_late_pct']:.0f}% wobec średniej {rk['base_rate_pct']:.0f}%"})
    if co.get("p90") is not None and co["p90"] > 0:
        out.append({"kind": "calc", "text": f"Limit zmian wynagrodzenia (art. 455 Pzp) i rezerwa w budżecie "
                    f"projektu ok. {max(co['p75'], 0):.0f}–{co['p90']:.0f}% wartości umowy.",
                    "basis": f"Δ kosztu p75–p90 w grupie porównawczej (n = {co['n']})"})
    for f in flags:
        for m in _CLAUSE.finditer(f["recommendation"]["text"] or ""):
            text = m.group(0).strip()
            out.append({"kind": "source", "text": text[0].upper() + text[1:] + ".",
                        "basis": f"katalog, kategoria {f['category']} · {f['cases']} z {f['n']} podobnych umów"})
    return out
