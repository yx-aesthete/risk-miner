"""Dowód na historii: czy flaga ryzyka postawiona w dniu podpisania umowy trafia w to, co się potem stało.

Dla każdej zakończonej umowy (ogłoszenie o wykonaniu, sekcja V) system ocenia ryzyko opóźnienia tak,
jakby znał tylko to, co było wiadome przy podpisaniu (moduł `signing`: wartość, tempo wydatków na miesiąc
planowanego czasu, UE, „zaprojektuj i wybuduj”, typ zamawiającego, zakres CPV). Dwa punkty odniesienia:
podobne umowy (treść tytułu + wartość) i sama wartość. Model i grupa porównawcza biorą wyłącznie inne umowy:
- `loo`: wszystkie pozostałe umowy poza umowami tego samego zamawiającego (bez przecieku przez zamawiającego),
- `time`: tylko wyniki opublikowane przed podpisaniem ocenianej umowy, bez jej zamawiającego („jakby system działał wtedy”).
Wynik porównujemy z faktem z pkt 5.3 („czy w pierwotnym terminie”) i z Δ kosztu (5.5 wobec 4.4).
Każda liczba ma n i przedział z bootstrapu, bo próba jest mała.
"""
from __future__ import annotations

import json
import math
import random
import sqlite3
from collections import Counter
from statistics import mean, quantiles

from riskminer import db, signing
from riskminer.analysis import _idf, _value_sim, stems, W_TEXT, W_VALUE

K = 10
MIN_CLASS = 10  # najmniej umów w terminie i po terminie, przy których liczymy miary
MIN_GROUP = 5
BOOT = 500
SEED = 2026


def load_cases(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute("""
        SELECT c.id, c.value, p.title, p.buyer_nip, p.buyer_name, p.cpv, c.signed_date, c.duration_text, c.eu_funded,
               ot.value_num AS on_time, cd.value_num AS cost_delta, n.published AS outcome_published, n.number,
               EXISTS(SELECT 1 FROM risk_event e WHERE e.contract_id=c.id AND e.category_code='JAKOSC_DANYCH'
                      AND e.status<>'rejected') AS suspect
        FROM contract c JOIN procedure p ON p.id=c.procedure_id
        JOIN cost_time ot ON ot.contract_id=c.id AND ot.metric='on_time'
        LEFT JOIN cost_time cd ON cd.contract_id=c.id AND cd.metric='cost_delta_pct'
        LEFT JOIN notice n ON n.source_id=ot.source_id
        WHERE ot.value_num IS NOT NULL AND in_sector(p.title, p.cpv)""").fetchall()
    return [dict(r) for r in rows]


def _peers(target: dict, cases: list[dict], mode: str) -> list[dict]:
    if mode == "time":
        signed = (target.get("signed_date") or "")[:10]  # tylko wyniki znane w dniu podpisania ocenianej umowy
        return [c for c in cases if signed and (c["outcome_published"] or "9999") < signed
                and (not target["buyer_nip"] or c["buyer_nip"] != target["buyer_nip"])]
    return [c for c in cases if c["id"] != target["id"] and (not target["buyer_nip"] or c["buyer_nip"] != target["buyer_nip"])]


def vectors(docs: dict, idf: dict) -> dict[int, dict[str, float]]:
    """Znormalizowane wektory TF-IDF liczone raz (kosinus = iloczyn skalarny), zgodne z analysis._cosine."""
    out = {}
    for cid, words in docs.items():
        tf = Counter(words)
        w = {t: n * idf.get(t, 1) for t, n in tf.items()}
        norm = math.sqrt(sum(v * v for v in w.values()))
        out[cid] = {t: v / norm for t, v in w.items()} if norm else {}
    return out


def predict(target: dict, peers: list[dict], vecs: dict[int, dict[str, float]]) -> dict | None:
    """Ryzyko opóźnienia = ważony odsetek opóźnionych w K najbardziej podobnych umowach."""
    if len(peers) < MIN_GROUP:
        return None
    q = vecs[target["id"]]
    scored = []
    for c in peers:
        vc = vecs[c["id"]]
        ts = sum(w * vc.get(t, 0.0) for t, w in q.items()) if q and vc else 0.0
        vs = _value_sim(target["value"], c["value"])
        scored.append((ts if vs is None else W_TEXT * ts + W_VALUE * vs, c))
    scored.sort(key=lambda x: -x[0])
    top = scored[:K]
    w = sum(max(s, 1e-6) for s, _ in top)
    p_late = sum(max(s, 1e-6) * (1 - c["on_time"]) for s, c in top) / w
    costs = [c["cost_delta"] for _, c in top if c["cost_delta"] is not None and not c["suspect"]]
    band = None
    if len(costs) >= 3:
        qs = quantiles(costs, n=10, method="inclusive")
        band = (qs[0], qs[8])
    return {"p_late": p_late, "cost_band": band, "group": [c["id"] for _, c in top]}


def auc(scores: list[float], labels: list[int]) -> float | None:
    """Pole pod krzywą ROC (Mann–Whitney przez rangi, remisy po połowie): 0,5 = rzut monetą, 1 = idealnie."""
    n_pos = sum(labels)
    n_neg = len(labels) - n_pos
    if not n_pos or not n_neg:
        return None
    order = sorted(range(len(scores)), key=lambda k: scores[k])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1  # średnia ranga grupy remisów
        i = j + 1
    rank_pos = sum(r for r, y in zip(ranks, labels) if y == 1)
    return (rank_pos - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)


def _flag_stats(rows: list[dict], top_share: float) -> dict:
    ranked = sorted(rows, key=lambda r: -r["p_late"])
    k = max(1, round(len(ranked) * top_share))
    flagged, rest = ranked[:k], ranked[k:]
    late_all = sum(r["late"] for r in rows)
    hit = sum(r["late"] for r in flagged)
    return {
        "flagged": k,
        "flagged_late": hit,
        "precision_pct": round(100 * hit / k, 1),
        "base_rate_pct": round(100 * late_all / len(rows), 1),
        "rest_late_pct": round(100 * sum(r["late"] for r in rest) / len(rest), 1) if rest else None,
        "recall_pct": round(100 * hit / late_all, 1) if late_all else None,
        "lift": round((hit / k) / (late_all / len(rows)), 2) if late_all else None,
    }


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 3)


def calibration(rows: list[dict], bins: int = 5) -> list[dict]:
    """Umowy w grupach według oceny z dnia podpisania: przewidziany a faktyczny odsetek opóźnień."""
    ranked = sorted(rows, key=lambda r: r["p_late"])
    out = []
    for b in range(bins):
        part = ranked[b * len(ranked) // bins:(b + 1) * len(ranked) // bins]
        if part:
            out.append({"group": b + 1, "n": len(part),
                        "predicted_pct": round(100 * mean(r["p_late"] for r in part), 1),
                        "actual_pct": round(100 * mean(r["late"] for r in part), 1)})
    return out


def _ci(values: list[float]) -> list[float] | None:
    vals = [v for v in values if v is not None]
    if len(vals) < 20:
        return None
    q = quantiles(vals, n=20, method="inclusive")
    return [round(q[0], 3), round(q[18], 3)]


def run(con: sqlite3.Connection, mode: str = "loo", top_share: float = 0.25, save: bool = True) -> dict:
    cases = load_cases(con)
    docs = {c["id"]: stems(c["title"] or "") for c in cases}
    idf = _idf(list(docs.values()))
    vecs = vectors(docs, idf)
    model = signing.out_of_fold(cases, mode)
    rows = []
    for t in cases:
        pred = predict(t, _peers(t, cases, mode), vecs)
        mp = model.get(t["id"])
        if pred is None or mp is None:
            continue
        inside = None
        if pred["cost_band"] and t["cost_delta"] is not None and not t["suspect"]:
            inside = pred["cost_band"][0] <= t["cost_delta"] <= pred["cost_band"][1]
        rows.append({"contract_id": t["id"], "number": t["number"], "title": t["title"], "value": t["value"],
                     "p_late": round(mp["p"], 3), "why": mp["why"], "p_similar": round(pred["p_late"], 3),
                     "late": 1 - int(t["on_time"]),
                     "cost_delta": t["cost_delta"], "cost_band": pred["cost_band"], "cost_inside": inside,
                     "group": pred["group"]})
    n_late = sum(r["late"] for r in rows)
    if min(n_late, len(rows) - n_late) < MIN_CLASS:
        why = ("w wariancie czasowym oceniamy tylko umowy, dla których przed podpisaniem znano już "
               f"co najmniej {signing.MIN_TRAIN} wyników; potrzeba dłuższej historii ogłoszeń o wykonaniu"
               if mode == "time" else "za mało zakończonych umów")
        err = {"mode": mode, "n": len(rows), "late": n_late,
                "error": f"za mało przypadków do wiarygodnej miary: {len(rows)} umów, w tym {n_late} po terminie "
                         f"(potrzeba co najmniej {MIN_CLASS} w terminie i {MIN_CLASS} po terminie). {why}."}
        if save:  # zapisany, żeby interfejs nie pokazywał starszego przebiegu jako aktualnego
            con.execute("INSERT INTO backtest_run(created_at, mode, metrics_json, cases_json) VALUES (?,?,?,?)",
                        (db.now(), mode, json.dumps(err, ensure_ascii=False), "[]"))
            con.commit()
        return {**err, "metrics": err, "cases": []}
    # punkt odniesienia: ta sama metoda bez treści (sama wartość umowy)
    empty = {k: {} for k in docs}
    base_scores, base_labels = [], []
    for t in cases:
        pred = predict(t, _peers(t, cases, mode), empty)
        if pred is not None and t["id"] in model:
            base_scores.append(pred["p_late"]); base_labels.append(1 - int(t["on_time"]))
    labels = [r["late"] for r in rows]
    scores = [r["p_late"] for r in rows]
    rnd = random.Random(SEED)
    boot_auc, boot_prec = [], []
    for _ in range(BOOT):
        sample = [rows[rnd.randrange(len(rows))] for _ in rows]
        boot_auc.append(auc([r["p_late"] for r in sample], [r["late"] for r in sample]))
        boot_prec.append(_flag_stats(sample, top_share)["precision_pct"])
    band_rows = [r for r in rows if r["cost_inside"] is not None]
    metrics = {
        "kind": "calc",
        "mode": mode,
        "n": len(rows),
        "late": sum(labels),
        "auc": _r(auc(scores, labels)),
        "auc_ci90": _ci(boot_auc),
        "auc_similar": _r(auc([r["p_similar"] for r in rows], labels)),
        "auc_value_only": round(auc(base_scores, base_labels) or 0, 3),
        "weights": signing.fit_all(cases).weights(),
        "flag_top": f"{round(top_share * 100)}% umów z najwyższym ryzykiem",
        **_flag_stats(rows, top_share),
        "precision_ci90": _ci(boot_prec),
        "calibration": calibration(rows),
        "cost_band_n": len(band_rows),
        "cost_band_coverage_pct": round(100 * mean(r["cost_inside"] for r in band_rows), 1) if band_rows else None,
        "method": "regresja logistyczna na cechach z dnia podpisania, uczona bez ocenianej umowy "
                  "(loo: bez umów tego samego zamawiającego; time: tylko na wcześniejszych wynikach)",
        "features_at_signing": [label for _, label in signing.FEATURES],
        "fact": "pkt 5.3 ogłoszenia o wykonaniu umowy: czy wykonano w pierwotnym terminie",
    }
    result = {"metrics": metrics, "cases": rows}
    if save:
        con.execute("INSERT INTO backtest_run(created_at, mode, metrics_json, cases_json) VALUES (?,?,?,?)",
                    (db.now(), mode, json.dumps(metrics, ensure_ascii=False), json.dumps(rows, ensure_ascii=False)))
        con.commit()
    return result


FACTS = {"TERMIN", "KOSZT"}


def showcase(con: sqlite3.Connection, cases: list[dict], limit: int = 3) -> list[dict]:
    """Przypadki pokazowe: najwyżej oceniane w dniu podpisania umowy, które naprawdę skończyły po terminie,
    z osią czasu ogłoszeń i cytatami przyczyn (zdarzenia potwierdzone albo czekające na eksperta)."""
    out = []
    for r in sorted((c for c in cases if c["late"] == 1), key=lambda c: -c["p_late"]):
        events = con.execute("""SELECT category_code, evidence_quote, evidence_ref, status FROM risk_event
                                WHERE contract_id=? AND status<>'rejected' AND category_code NOT IN ('JAKOSC_DANYCH', 'ADMINISTRACYJNE')
                                ORDER BY id""", (r["contract_id"],)).fetchall()
        if not any(e["category_code"] not in FACTS for e in events):
            continue  # pokazujemy przypadki z przyczyną (cytat z pkt 5.3/5.4), nie same fakty termin/koszt
        timeline = con.execute("""SELECT n.published, n.notice_type, n.number, n.url FROM notice n
            WHERE n.source_id IN (SELECT source_id FROM contract WHERE id=:c
                                  UNION SELECT source_id FROM contract_change WHERE contract_id=:c
                                  UNION SELECT source_id FROM cost_time WHERE contract_id=:c)
            ORDER BY n.published""", {"c": r["contract_id"]}).fetchall()
        signed = con.execute("SELECT signed_date, duration_text FROM contract WHERE id=?", (r["contract_id"],)).fetchone()
        out.append({**r, "signed_date": signed[0], "duration_text": signed[1],
                    "events": [dict(e) for e in events], "timeline": [dict(t) for t in timeline]})
        if len(out) >= limit:
            break
    return out
