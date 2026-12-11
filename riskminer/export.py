"""Eksport rekordów do CSV i JSON (opis zadania pkt 5 „Struktura wyniku”)."""
from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path

TABLES = ("backtest_run", "source", "project", "procedure", "notice", "contract", "contract_change", "cost_time",
          "risk_category", "risk_event", "link", "review_log", "analysis", "ops_log", "document", "monitor_alert",
          "notice_ref")


def export_all(con: sqlite3.Connection, out_dir: Path) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for t in TABLES:
        cur = con.execute(f"SELECT * FROM {t}")
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        if t == "notice":
            for r in rows:
                r.pop("raw_json", None)
            cols = [c for c in cols if c != "raw_json"]
        with (out_dir / f"{t}.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
        (out_dir / f"{t}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        counts[t] = len(rows)
    return counts
