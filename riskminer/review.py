"""Decyzje eksperta: zatwierdź, popraw, odrzuć, oznacz jako wzorcowe. Każda decyzja trafia do review_log."""
from __future__ import annotations

import json
import sqlite3

from riskminer import db

EDITABLE = {
    "risk_event": ("category_code", "cause", "effect_cost", "effect_days", "effect_basis", "mitigation", "status",
                   "is_exemplary"),
    "link": ("status", "confidence", "basis"),
    "risk_category": ("name", "description", "keywords", "mitigations", "status"),
}
KEY = {"risk_event": "id", "link": "id", "risk_category": "code"}
ACTIONS = {"approve": "approved", "reject": "rejected", "correct": "corrected"}


def _row(con: sqlite3.Connection, table: str, key: str | int) -> dict:
    r = con.execute(f"SELECT * FROM {table} WHERE {KEY[table]}=?", (key,)).fetchone()
    if r is None:
        raise KeyError(f"{table} {key} nie istnieje")
    return dict(r)


def decide(con: sqlite3.Connection, table: str, key: str | int, action: str, reviewer: str,
           changes: dict | None = None, note: str | None = None) -> dict:
    """Zapisz decyzję eksperta. `changes` to poprawione pola (tylko dozwolone)."""
    if table not in EDITABLE:
        raise ValueError(f"Tabela {table} nie podlega przeglądowi")
    if action not in (*ACTIONS, "mark_exemplary", "edit"):
        raise ValueError(f"Nieznana decyzja: {action}")
    if not reviewer.strip():
        raise ValueError("Podaj, kto podejmuje decyzję")
    changes = dict(changes or {})
    bad = set(changes) - set(EDITABLE[table])
    if bad:
        raise ValueError(f"Pól nie można edytować: {', '.join(sorted(bad))}")
    if action in ACTIONS and "status" in EDITABLE[table] and table != "risk_category":
        changes["status"] = ACTIONS[action]
    if action == "mark_exemplary":
        changes["is_exemplary"] = 1
    if table == "risk_event" and "effect_days" in changes:
        changes["effect_basis"] = "korekta eksperta"  # stara metoda wyliczenia już nie opisuje wartości
    old = _row(con, table, key)
    if changes:
        sets = ",".join(f"{c}=?" for c in changes)
        con.execute(f"UPDATE {table} SET {sets} WHERE {KEY[table]}=?", [*changes.values(), key])
    con.execute(
        "INSERT INTO review_log(entity, entity_id, action, old_json, new_json, reviewer, note, at) VALUES (?,?,?,?,?,?,?,?)",
        (table, str(key), action, json.dumps({c: old.get(c) for c in changes}, ensure_ascii=False),
         json.dumps(changes, ensure_ascii=False), reviewer, note, db.now()),
    )
    con.commit()
    return _row(con, table, key)


def propose_category(con: sqlite3.Connection, code: str, name: str, description: str, keywords: str,
                     mitigations: str, sector: str, origin: str = "expert") -> None:
    """Nowa kategoria katalogu (otwarty katalog). Z modelu trafia jako „proposed” do zatwierdzenia."""
    status = "approved" if origin == "expert" else "proposed"
    con.execute(
        "INSERT INTO risk_category(code, sector_code, name, description, keywords, mitigations, status, origin)"
        " VALUES (?,?,?,?,?,?,?,?)", (code, sector, name, description, keywords, mitigations, status, origin))
    con.commit()


def history(con: sqlite3.Connection, table: str, key: str | int) -> list[dict]:
    rows = con.execute("SELECT * FROM review_log WHERE entity=? AND entity_id=? ORDER BY id",
                       (table, str(key))).fetchall()
    return [dict(r) for r in rows]
