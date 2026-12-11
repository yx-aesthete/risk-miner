"""Analiza nowej inwestycji: grupa porównawcza, prognoza odchyleń z n, flagi, rekomendacje.

Rozróżnienie wymagane w opisie zadania (pkt 3): każda pozycja wyniku ma `kind`:
- source: dane źródłowe (ogłoszenia BZP, tekst użytkownika),
- calc: obliczenia reguł (podobieństwo, kwantyle, odsetki),
- model: wniosek modelu językowego (opcjonalny, lokalny; propozycje kategorii zmian, zawsze do decyzji eksperta).
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter
from statistics import quantiles

from riskminer import db

STEM_LEN = 6  # prosty rdzeń dla polskiej fleksji: pierwsze 6 liter słowa
MIN_WORD = 4
STOP = {"oraz", "który", "która", "które", "dla", "przez", "wraz", "zakresie", "ramach", "zadania",
        "zadanie", "zamówienia", "zamówienie", "przedmiotem", "jest", "będzie", "gminy", "gmina",
        "wykonanie", "realizacja", "roboty", "robót", "budowlane", "budowlanych", "części", "numer"}
TOP_K = 25  # baza ma setki umów: większa grupa daje węższą niepewność przy wciąż wysokim podobieństwie
W_TEXT, W_VALUE = 0.7, 0.3


def stems(text: str) -> list[str]:
    words = re.findall(r"[a-ząćęłńóśźż]+", (text or "").lower())
    return [w[:STEM_LEN] for w in words if len(w) >= MIN_WORD and w not in STOP]


def extract_features(text: str) -> dict:
    """Cechy liczbowe z opisu użytkownika (reguły, bez modelu)."""
    low = text.lower().replace("\xa0", " ")
    feats: dict = {}
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(mln|milion)", low)
    if m:
        feats["value_pln"] = float(m.group(1).replace(",", ".")) * 1e6
    else:
        m = re.search(r"(\d[\d ]{3,})(?:[.,]\d+)?\s*(?:zł|pln)", low)
        if m:
            feats["value_pln"] = float(m.group(1).replace(" ", ""))
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*km", low)
    if m:
        feats["network_km"] = float(m.group(1).replace(",", "."))
    m = re.search(r"(\d+)\s*(?:miesi|mies\.)", low)
    if m:
        feats["duration_months"] = int(m.group(1))
    return feats


def _idf(docs: list[list[str]]) -> dict[str, float]:
    df = Counter(s for d in docs for s in set(d))
    n = len(docs)
    return {s: math.log((1 + n) / (1 + c)) + 1 for s, c in df.items()}


def _cosine(a: Counter, b: Counter, idf: dict[str, float]) -> tuple[float, list[str]]:
    common = set(a) & set(b)
    dot = sum(a[s] * b[s] * idf.get(s, 1) ** 2 for s in common)
    na = math.sqrt(sum((v * idf.get(s, 1)) ** 2 for s, v in a.items()))
    nb = math.sqrt(sum((v * idf.get(s, 1)) ** 2 for s, v in b.items()))
    if not na or not nb:
        return 0.0, []
    top = sorted(common, key=lambda s: -(a[s] * b[s] * idf.get(s, 1) ** 2))[:6]
    return dot / (na * nb), top


def _value_sim(a: float | None, b: float | None) -> float | None:
    if not a or not b:
        return None
    return max(0.0, 1 - abs(math.log10(a / b)) / 2)  # 1 = ta sama wartość, 0 = różnica 100×


def _cases(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute("""
        SELECT c.id, c.value, c.description, c.contract_key, p.title, p.buyer_name, p.buyer_city,
               (SELECT value_num FROM cost_time WHERE contract_id=c.id AND metric='on_time') AS on_time,
               (SELECT value_num FROM cost_time WHERE contract_id=c.id AND metric='cost_delta_pct') AS cost_delta,
               (SELECT basis FROM cost_time WHERE contract_id=c.id AND metric='on_time') AS ref,
               EXISTS(SELECT 1 FROM risk_event WHERE contract_id=c.id AND category_code='JAKOSC_DANYCH'
                      AND status<>'rejected') AS suspect
        FROM contract c JOIN procedure p ON p.id=c.procedure_id
        WHERE in_sector(p.title, p.cpv)""").fetchall()
    return [dict(r) for r in rows]


def find_similar(con: sqlite3.Connection, text: str, feats: dict, k: int = TOP_K) -> list[dict]:
    cases = _cases(con)
    docs = [stems(f"{c['title']} {c['description'] or ''}") for c in cases]
    idf = _idf(docs + [stems(text)])
    q = Counter(stems(text))
    scored = []
    for c, d in zip(cases, docs):
        ts, common = _cosine(q, Counter(d), idf)
        vs = _value_sim(feats.get("value_pln"), c["value"])
        score = ts if vs is None else W_TEXT * ts + W_VALUE * vs
        why = [f"wspólne pojęcia: {', '.join(common)}"] if common else []
        if vs is not None:
            why.append(f"wartość umowy {c['value']:,.0f} zł vs planowana {feats['value_pln']:,.0f} zł".replace(",", " "))
        scored.append({**c, "score": round(score, 3), "text_sim": round(ts, 3),
                       "value_sim": None if vs is None else round(vs, 3), "why": why})
    scored.sort(key=lambda r: -r["score"])
    return [s for s in scored[:k] if s["score"] > 0]


def _q(values: list[float]) -> dict | None:
    if len(values) < 3:
        return {"n": len(values), "values": values} if values else None
    p = quantiles(values, n=10, method="inclusive")
    return {"n": len(values), "p10": round(p[0], 1), "p50": round(p[4], 1), "p90": round(p[8], 1)}


def forecast(similar: list[dict]) -> dict:
    timed = [s for s in similar if s["on_time"] is not None]
    late = [s for s in timed if s["on_time"] == 0]
    costs = [s["cost_delta"] for s in similar if s["cost_delta"] is not None and not s["suspect"]]
    return {
        "kind": "calc",
        "delay_share": {"late": len(late), "n": len(timed),
                        "pct": round(100 * len(late) / len(timed), 1) if timed else None},
        "cost_delta_pct": _q(costs),
        "excluded_suspect": sum(1 for s in similar if s["suspect"]),
        "uncertainty": ("mała próba: traktuj jako sygnał, nie prognozę" if len(timed) < 10
                        else "próba umiarkowana: przedział, nie wartość punktowa"),
    }


def flags(con: sqlite3.Connection, similar: list[dict]) -> list[dict]:
    """Czerwone flagi: kategorie zdarzeń w grupie porównawczej, z przypadkami i działaniami zaradczymi."""
    ids = [s["id"] for s in similar]
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    rows = con.execute(f"""
        SELECT e.category_code, rc.name, rc.mitigations, COUNT(DISTINCT e.contract_id) AS cnt,
               GROUP_CONCAT(e.evidence_ref, ' | ') AS refs
        FROM risk_event e JOIN risk_category rc ON rc.code=e.category_code
        WHERE e.contract_id IN ({marks}) AND e.status<>'rejected' AND e.category_code NOT IN ('JAKOSC_DANYCH', 'ADMINISTRACYJNE')
        GROUP BY e.category_code ORDER BY cnt DESC""", ids).fetchall()
    return [{"kind": "calc", "category": r["category_code"], "name": r["name"],
             "cases": r["cnt"], "n": len(ids), "evidence": r["refs"].split(" | ")[:5],
             "recommendation": {"kind": "source", "text": r["mitigations"],
                                "basis": f"katalog zdarzeń, kategoria {r['category_code']}"}}
            for r in rows]


def _plan_check():
    from riskminer import plan_check  # import w funkcji: plan_check korzysta z backtest, a ten z analysis
    return plan_check


def analyze_new(con: sqlite3.Connection, text: str, document: dict | None = None) -> dict:
    """Analiza z opisu; `document` (wynik documents.register) dokłada tekst i zagadnienia ze stronami."""
    if document:
        text = f"{text}\n{document['text']}".strip()
    feats = extract_features(text)
    similar = find_similar(con, text, feats)
    found = flags(con, similar)
    pc = _plan_check()
    plan = pc.check(con, text, feats, similar)
    result = {
        "features": {"kind": "calc", "values": feats, "basis": "reguły na tekście opisu"},
        "similar": [{"kind": "calc", **{k: s[k] for k in ("id", "title", "buyer_name", "buyer_city", "value",
                                                       "on_time", "cost_delta", "score", "why", "ref")}}
                    for s in similar],
        "forecast": forecast(similar),
        "flags": found,
        "plan": plan,
        "clauses": pc.clauses(found, plan),
        "document": None if not document else {
            "kind": "source", "document_id": document["document_id"], "scanned_pages": document["scanned_pages"],
            "issues": document["findings"]},
    }
    cur = con.execute("INSERT INTO analysis(created_at, input_text, features_json, result_json) VALUES (?,?,?,?)",
                      (db.now(), text, json.dumps(feats, ensure_ascii=False), json.dumps(result, ensure_ascii=False)))
    con.commit()
    return {"analysis_id": cur.lastrowid, **result}
