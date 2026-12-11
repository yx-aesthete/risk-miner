"""Migawka bazy do pokazu: pełne półrocze ogłoszeń BZP (I–VI 2025) bez czekania na pobieranie.

Migawkę zbudował ten sam potok (`ingest` → `analyze` → `backtest`); `ingest` na niej dokłada tylko nowe ogłoszenia.
Nie nadpisuje istniejącej bazy z danymi bez `force`, żeby nie skasować decyzji eksperta.
"""
from __future__ import annotations

import gzip
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from riskminer.config import ROOT

SNAPSHOT = ROOT / "data" / "demo" / "riskminer-demo.sqlite.gz"


def _has_data(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as con:
            return con.execute("SELECT COUNT(*) FROM contract").fetchone()[0] > 0
    except sqlite3.Error:
        return False


def restore(db_path: Path, force: bool = False) -> dict:
    if _has_data(db_path) and not force:
        return {"restored": False, "reason": "baza już ma dane; użyj --force, żeby ją zastąpić migawką"}
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".tmp")
    with gzip.open(SNAPSHOT, "rb") as src, open(tmp, "wb") as dst:  # najpierw obok, potem podmiana w jednym kroku
        shutil.copyfileobj(src, dst)
    with closing(sqlite3.connect(tmp)) as con:
        n = con.execute("SELECT COUNT(*) FROM contract").fetchone()[0]
    for suffix in ("-wal", "-shm"):
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    os.replace(tmp, db_path)
    return {"restored": True, "contracts": n, "path": str(db_path),
            "note": "jeśli interfejs był uruchomiony, uruchom go ponownie"}
