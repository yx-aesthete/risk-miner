"""Zdarzenia ryzyka z reguł: tekst zmian umów → kategoria katalogu z cytatem; wynik umowy → skutki.

Każde zdarzenie ma status „proposed” do czasu decyzji eksperta. Ponowna analiza przelicza tylko
zdarzenia wciąż oczekujące; zatwierdzone, poprawione i odrzucone zostają nietknięte.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from pathlib import Path

from riskminer import effects

ANOMALY_COST_PCT = 100.0  # |Δ koszt| powyżej tego progu traktujemy jako podejrzany błąd danych
_SENT_SPLIT = re.compile(r"(?<=[.;!?])\s+")


NON_RISK = {"JAKOSC_DANYCH", "ADMINISTRACYJNE"}  # rejestrowane, ale nie liczone jako zdarzenia ryzyka we flagach


def load_catalog(con: sqlite3.Connection, path: Path, sector: str) -> int:
    """Wczytaj katalog startowy. Nowe kategorie dopisuje, a startowe, których ekspert nie edytował, odświeża.
    Kategorie zmienione lub dodane przez eksperta zostają nietknięte."""
    data = json.loads(path.read_text(encoding="utf-8"))
    edited = {r[0] for r in con.execute("SELECT entity_id FROM review_log WHERE entity='risk_category'")}
    added = 0
    for c in data["categories"]:
        cur = con.execute(
            "INSERT OR IGNORE INTO risk_category(code, sector_code, name, description, keywords, mitigations, status, origin)"
            " VALUES (?,?,?,?,?,?,'approved','start')",
            (c["code"], sector, c["name"], c["description"], c["keywords"], c["mitigations"]),
        )
        added += cur.rowcount
        if not cur.rowcount and c["code"] not in edited:
            con.execute("UPDATE risk_category SET name=?, description=?, keywords=?, mitigations=? WHERE code=? AND origin='start'",
                        (c["name"], c["description"], c["keywords"], c["mitigations"], c["code"]))
    con.commit()
    return added


def _categories(con: sqlite3.Connection) -> list[sqlite3.Row]:
    return con.execute(
        "SELECT code, keywords, mitigations FROM risk_category WHERE status='approved' AND keywords<>''"
    ).fetchall()


def classify_text(text: str, categories: list) -> list[dict]:
    """Kategorie, których słowa kluczowe występują w tekście, z najlepszym zdaniem jako cytatem."""
    low = (text or "").lower()
    out = []
    for cat in categories:
        keys = [k for k in cat["keywords"].split("|") if k]
        hits = [k for k in keys if k.lower() in low]
        if not hits:
            continue
        sentences = _SENT_SPLIT.split(text)
        quote = next((s for s in sentences if any(h.lower() in s.lower() for h in hits)), text)
        out.append({
            "code": cat["code"], "hits": hits, "quote": quote.strip()[:600],
            "confidence": min(0.9, 0.5 + 0.1 * len(hits)), "mitigation": cat["mitigations"],
        })
    return out


EXEMPLAR_SIM = 0.45  # podobieństwo zdania do wzorca eksperta, od którego proponujemy jego kategorię


def exemplars(con: sqlite3.Connection) -> list[dict]:
    """Wzorce eksperta: zdarzenia oznaczone jako wzorcowe albo poprawione (kategoria ustalona przez człowieka)."""
    from riskminer.analysis import stems  # import w funkcji: analysis nie zależy od risk
    rows = con.execute("""SELECT id, category_code, evidence_quote FROM risk_event
                          WHERE (is_exemplary=1 OR status='corrected') AND status<>'rejected'""").fetchall()
    return [{"id": r["id"], "code": r["category_code"], "stems": Counter(stems(r["evidence_quote"]))} for r in rows]


def match_exemplars(text: str, found: set[str], patterns: list[dict]) -> list[dict]:
    """Kategorie z wzorców eksperta dla tekstu, którego słowa kluczowe katalogu nie złapały."""
    if not patterns or not text:
        return []
    from riskminer.analysis import _cosine, stems
    q = Counter(stems(text))
    best: dict[str, tuple[float, int]] = {}
    for p in patterns:
        if p["code"] in found:
            continue
        sim, _ = _cosine(q, p["stems"], {})
        if sim >= EXEMPLAR_SIM and sim > best.get(p["code"], (0, 0))[0]:
            best[p["code"]] = (sim, p["id"])
    return [{"code": code, "quote": text.strip()[:600], "confidence": round(min(0.9, 0.4 + 0.5 * sim), 2),
             "exemplar": ex_id} for code, (sim, ex_id) in best.items()]


def _clear_pending(con: sqlite3.Connection, contract_id: int) -> None:
    con.execute("DELETE FROM risk_event WHERE contract_id=? AND method='rule' AND status='proposed'"
                " AND document_id IS NULL",  # zdarzenia z wgranych dokumentów nie są przeliczane z ogłoszeń
                (contract_id,))


def _already_reviewed(con: sqlite3.Connection, contract_id: int, change_id: int | None, code: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM risk_event WHERE contract_id=? AND IFNULL(change_id,0)=IFNULL(?,0) AND category_code=?"
        " AND status<>'proposed'", (contract_id, change_id, code)).fetchone()
    return row is not None


def _add(con: sqlite3.Connection, **ev) -> None:
    if _already_reviewed(con, ev["contract_id"], ev.get("change_id"), ev["category_code"]):
        return
    if ev.get("change_id") and con.execute(
            "SELECT 1 FROM risk_event WHERE change_id=? AND category_code=? AND method<>'rule'",
            (ev["change_id"], ev["category_code"])).fetchone():
        return  # ta sama kategoria już zaproponowana przez model albo dodana przez eksperta
    cols = ",".join(ev)
    con.execute(f"INSERT INTO risk_event({cols}) VALUES ({','.join('?' for _ in ev)})", list(ev.values()))


def _change_events(con: sqlite3.Connection, contract_id: int, categories: list,
                   patterns: list[dict] | None = None) -> None:
    rows = con.execute(
        "SELECT ch.*, n.number FROM contract_change ch JOIN notice n ON n.id=ch.notice_id WHERE ch.contract_id=?",
        (contract_id,)).fetchall()
    c = con.execute("SELECT signed_date, duration_text FROM contract WHERE id=?", (contract_id,)).fetchone()
    end = effects.planned_end(c["signed_date"], c["duration_text"]) if c else None
    signed = effects.signed_on(c["signed_date"]) if c else None
    for ch in rows:
        ext = effects.extension_days(f"{ch['reason'] or ''} {ch['description'] or ''}", end, signed)
        seen: set[str] = set()  # jedno zdarzenie na zmianę i kategorię; przyczyna (5.3) ma pierwszeństwo
        for field, point in (("reason", "5.3"), ("description", "5.4")):
            for m in classify_text(ch[field] or "", categories):
                if m["code"] in seen:
                    continue
                seen.add(m["code"])
                term = m["code"] == "TERMIN" and ext is not None
                _add(con, contract_id=contract_id, change_id=ch["id"], category_code=m["code"],
                     cause=ch["reason"], effect_cost=ch["value"] if ch["price_increase"] else None,
                     effect_days=ext[0] if term else None, effect_basis=ext[1] if term else None,
                     mitigation=m["mitigation"], evidence_quote=m["quote"],
                     evidence_ref=f"{ch['number']} pkt {point}", method="rule",
                     confidence=m["confidence"], source_id=ch["source_id"])
            for m in match_exemplars(ch[field] or "", seen, patterns or []):
                seen.add(m["code"])
                _add(con, contract_id=contract_id, change_id=ch["id"], category_code=m["code"],
                     cause=f"podobne do wzorca eksperta (zdarzenie #{m['exemplar']})",
                     effect_cost=ch["value"] if ch["price_increase"] else None, evidence_quote=m["quote"],
                     evidence_ref=f"{ch['number']} pkt {point}", method="rule",
                     confidence=m["confidence"], source_id=ch["source_id"])


def _metric(con: sqlite3.Connection, contract_id: int, metric: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM cost_time WHERE contract_id=? AND metric=?",
                       (contract_id, metric)).fetchone()


def _outcome_events(con: sqlite3.Connection, contract_id: int) -> None:
    on_time = _metric(con, contract_id, "on_time")
    if on_time and on_time["value_num"] == 0:
        _add(con, contract_id=contract_id, category_code="TERMIN", cause=None,
             evidence_quote="Czy umowę wykonano w pierwotnie określonym terminie: Nie",
             evidence_ref=on_time["basis"], method="rule", confidence=1.0, source_id=on_time["source_id"])
    delta = _metric(con, contract_id, "cost_delta_pct")
    paid = _metric(con, contract_id, "value_paid")
    signed = _metric(con, contract_id, "value_signed")
    if not (delta and paid and signed):
        return
    quote = (f"Wartość umowy: {signed['value_num']:,.2f} PLN; wypłacono: {paid['value_num']:,.2f} PLN "
             f"(Δ {delta['value_num']:+.1f}%)").replace(",", " ")
    refs = f"{signed['basis']}; {paid['basis']}"
    if abs(delta["value_num"]) > ANOMALY_COST_PCT:
        _add(con, contract_id=contract_id, category_code="JAKOSC_DANYCH",
             cause=f"Odchylenie {delta['value_num']:+.1f}% przekracza próg {ANOMALY_COST_PCT:.0f}%: możliwa pomyłka w ogłoszeniu",
             evidence_quote=quote, evidence_ref=refs, method="rule", confidence=0.7, source_id=paid["source_id"])
    elif delta["value_num"] > 0:
        _add(con, contract_id=contract_id, category_code="KOSZT", cause=None,
             effect_cost=paid["value_num"] - signed["value_num"], evidence_quote=quote, evidence_ref=refs,
             method="rule", confidence=1.0, source_id=paid["source_id"])


def analyze_contract(con: sqlite3.Connection, contract_id: int, patterns: list[dict] | None = None) -> None:
    _clear_pending(con, contract_id)
    _change_events(con, contract_id, _categories(con), exemplars(con) if patterns is None else patterns)
    _outcome_events(con, contract_id)


def analyze_all(con: sqlite3.Connection) -> dict:
    ids = [r[0] for r in con.execute("SELECT id FROM contract")]
    patterns = exemplars(con)
    for cid in ids:
        analyze_contract(con, cid, patterns)
    con.commit()
    rows = con.execute("SELECT category_code, COUNT(*) FROM risk_event GROUP BY 1 ORDER BY 2 DESC").fetchall()
    return {"contracts": len(ids), "events": {r[0] or "?": r[1] for r in rows}}
