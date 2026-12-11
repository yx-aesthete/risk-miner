"""Monitorowanie umów w toku: nowe ogłoszenie o zmianie → alert z oceną istotności i źródłem.

Umowa w toku = jest w bazie, nie ma jeszcze ogłoszenia o wykonaniu (brak faktu z pkt 5.3).
Istotność (reguły, `calc`): wzrost wynagrodzenia ≥ 5% wartości albo kategoria terminu/kosztu → wysoka;
inne zdarzenie z katalogu → średnia; zmiana bez zdarzenia → informacja.
Alert ma odwołanie do ogłoszenia; każda zmiana daje najwyżej jeden alert (ponowne uruchomienie nie dubluje).
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

from riskminer import db, ingest, risk

HIGH_COST_PCT = 5.0
HIGH_CATS = {"TERMIN", "KOSZT", "WYKONAWCA"}


def _in_progress_changes(con: sqlite3.Connection) -> list[sqlite3.Row]:
    return con.execute("""
        SELECT ch.id AS change_id, ch.contract_id, ch.value, ch.price_increase, ch.reason, ch.description,
               n.number, n.published, c.value AS contract_value, p.title
        FROM contract_change ch JOIN notice n ON n.id=ch.notice_id
        JOIN contract c ON c.id=ch.contract_id JOIN procedure p ON p.id=c.procedure_id
        WHERE in_sector(p.title, p.cpv)
          AND NOT EXISTS (SELECT 1 FROM cost_time t WHERE t.contract_id=ch.contract_id AND t.metric='on_time')
          AND NOT EXISTS (SELECT 1 FROM monitor_alert a WHERE a.change_id=ch.id)
        ORDER BY n.published""").fetchall()


def assess(row: sqlite3.Row | dict, categories: list[str]) -> tuple[str, str]:
    parts, severity = [], "informacja"
    if row["price_increase"] and row["value"] and row["contract_value"]:
        pct = 100 * row["value"] / row["contract_value"]
        parts.append(f"wzrost wynagrodzenia o {row['value']:,.0f} zł ({pct:+.1f}% wartości umowy)".replace(",", " "))
        if pct >= HIGH_COST_PCT:
            severity = "wysoka"
    if categories:
        parts.append("zdarzenia: " + ", ".join(sorted(set(categories))))
        if HIGH_CATS & set(categories):
            severity = "wysoka"
        elif severity == "informacja":
            severity = "średnia"
    if not parts:
        parts.append((row["reason"] or row["description"] or "zmiana umowy bez opisu")[:200])
    return severity, "; ".join(parts)


def scan(con: sqlite3.Connection) -> list[dict]:
    out = []
    for r in _in_progress_changes(con):
        risk.analyze_contract(con, r["contract_id"])
        cats = [e[0] for e in con.execute("SELECT category_code FROM risk_event WHERE change_id=? AND status<>'rejected'"
                                          " AND category_code NOT IN ('JAKOSC_DANYCH', 'ADMINISTRACYJNE')",
                                          (r["change_id"],))]
        severity, summary = assess(r, cats)
        con.execute("""INSERT OR IGNORE INTO monitor_alert(created_at, contract_id, change_id, severity, summary, evidence_ref)
                       VALUES (?,?,?,?,?,?)""", (db.now(), r["contract_id"], r["change_id"], severity, summary,
                                                 f"{r['number']} ({r['published'][:10] if r['published'] else 'brak daty'})"))
        out.append({"contract_id": r["contract_id"], "title": r["title"], "severity": severity, "summary": summary,
                    "ref": r["number"]})
    db.log_op(con, "monitor", "scan", {"alerts": len(out)})
    con.commit()
    return out


def run(con: sqlite3.Connection, sector: dict, cache_dir: Path, days: int = 7, fetch: bool = True) -> dict:
    """Pobierz ogłoszenia z ostatnich dni (opcjonalnie) i wystaw alerty dla umów w toku."""
    fetched = None
    if fetch:
        end = dt.date.today()
        fetched = ingest.run(con, sector, end - dt.timedelta(days=days), end, cache_dir)
    alerts = scan(con)
    counts: dict[str, int] = {}
    for a in alerts:
        counts[a["severity"]] = counts.get(a["severity"], 0) + 1
    return {"fetched": fetched, "new_alerts": len(alerts), "by_severity": counts}
