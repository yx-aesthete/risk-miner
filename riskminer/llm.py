"""Opcjonalny model językowy: propozycje kategorii dla zmian umów, których reguły katalogu nie przypisały.

Zasady:
- działa przez dowolne API zgodne z OpenAI (lokalna Ollama, vLLM, dostawca w UE), wybór w konfiguracji,
- model widzi tylko listę kategorii katalogu i tekst zmiany z ogłoszenia (dane publiczne),
- cytat zwrócony przez model musi dosłownie występować w tekście źródła; inaczej propozycję odrzucamy,
- wynik to zdarzenie z metodą `model` (w interfejsie: „wniosek modelu”), zawsze „do decyzji eksperta”.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import urllib.request

from riskminer import db

CONFIDENCE = 0.5          # niższa niż reguł: wniosek modelu zawsze do sprawdzenia
TIMEOUT_S = 120
MAX_TEXT = 1500

PROMPT = """Jesteś asystentem eksperta od inwestycji wodno-kanalizacyjnych. Przypisz przyczynę zmiany umowy
do JEDNEJ kategorii z listy albo odpowiedz null, jeśli żadna nie pasuje.
Kategorie:
{cats}

Tekst zmiany umowy (z ogłoszenia BZP):
\"\"\"{text}\"\"\"

Odpowiedz wyłącznie JSON: {{"category": "KOD albo null", "quote": "dosłowny fragment tekstu, który to uzasadnia", "why": "jedno zdanie"}}"""


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def unclassified(con: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return con.execute("""
        SELECT ch.id, ch.contract_id, ch.reason, ch.description, ch.source_id, n.number
        FROM contract_change ch JOIN notice n ON n.id=ch.notice_id
        JOIN contract c ON c.id=ch.contract_id JOIN procedure p ON p.id=c.procedure_id
        WHERE in_sector(p.title, p.cpv) AND NOT EXISTS (SELECT 1 FROM risk_event e WHERE e.change_id=ch.id)
        ORDER BY ch.id LIMIT ?""", (limit,)).fetchall()


def ask(base_url: str, model: str, prompt: str, api_key: str | None = None) -> dict | None:
    body = json.dumps({"model": model, "temperature": 0, "response_format": {"type": "json_object"},
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {api_key}"} if api_key else {})})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        content = json.loads(resp.read())["choices"][0]["message"]["content"]
    m = re.search(r"\{.*\}", content, re.S)
    return json.loads(m.group(0)) if m else None


def validate(answer: dict | None, text: str, codes: set[str]) -> dict | None:
    """Przyjmij tylko znaną kategorię i cytat obecny dosłownie w źródle."""
    if not answer:
        return None
    code = str(answer.get("category") or "").strip().upper()
    quote = str(answer.get("quote") or "").strip().strip("„”\"")
    if code not in codes or len(quote) < 8 or _norm(quote) not in _norm(text):
        return None
    return {"code": code, "quote": quote, "why": str(answer.get("why") or "")[:300]}


def classify(con: sqlite3.Connection, base_url: str, model: str, limit: int = 60,
             api_key_env: str | None = None) -> dict:
    cats = con.execute("""SELECT code, name, description FROM risk_category WHERE status='approved'
                          AND code NOT IN ('KOSZT', 'JAKOSC_DANYCH', 'TERMIN')""").fetchall()
    codes = {c["code"] for c in cats}
    cat_text = "\n".join(f"- {c['code']}: {c['name']} ({c['description']})" for c in cats)
    api_key = os.environ.get(api_key_env) if api_key_env else None
    stats = {"asked": 0, "accepted": 0, "rejected_quote_or_category": 0, "none": 0, "errors": 0}
    for ch in unclassified(con, limit):
        text = f"{ch['reason'] or ''}\n{ch['description'] or ''}".strip()[:MAX_TEXT]
        stats["asked"] += 1
        try:
            ans = ask(base_url, model, PROMPT.format(cats=cat_text, text=text), api_key)
        except Exception as exc:  # sieć, czas, zły JSON: liczymy i idziemy dalej
            stats["errors"] += 1
            db.log_op(con, "model", "error", {"change_id": ch["id"], "error": str(exc)[:200]})
            con.commit()  # bez otwartej transakcji na czas kolejnego zapytania do modelu
            continue
        if ans and str(ans.get("category")).lower() in ("null", "none", ""):
            stats["none"] += 1
            continue
        ok = validate(ans, text, codes)
        if not ok:
            stats["rejected_quote_or_category"] += 1
            db.log_op(con, "model", "rejected", {"change_id": ch["id"], "answer": ans})
            con.commit()
            continue
        con.execute("""INSERT INTO risk_event(contract_id, change_id, category_code, cause, evidence_quote, evidence_ref,
                       method, confidence, status, source_id) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (ch["contract_id"], ch["id"], ok["code"], f"wniosek modelu {model}: {ok['why']}", ok["quote"],
                     f"{ch['number']} pkt 5.3/5.4", "model", CONFIDENCE, "proposed", ch["source_id"]))
        stats["accepted"] += 1
        con.commit()
    db.log_op(con, "model", "classify", {"model": model, "base_url": base_url, **stats})
    con.commit()
    return stats
