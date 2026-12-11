"""Dostęp do bazy SQLite: połączenie, schemat, wstawianie z identyfikowalnością."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _migrate(con: sqlite3.Connection) -> None:
    """Kolumny dodane po pierwszej wersji schematu (bazy utworzone wcześniej, np. migawka)."""
    cols = {r[1] for r in con.execute("PRAGMA table_info(risk_event)")}
    if "effect_basis" not in cols:
        try:
            con.execute("ALTER TABLE risk_event ADD COLUMN effect_basis TEXT")
            con.commit()
        except sqlite3.OperationalError:  # inny proces dodał kolumnę w tym samym momencie
            con.rollback()


def connect(path: str | Path) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    # timeout: pobieranie w tle i interfejs mogą pisać jednocześnie (WAL pozwala czytać w trakcie zapisu)
    con = sqlite3.connect(path, check_same_thread=False, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        pass  # baza zajęta przez inny proces; zostaje dotychczasowy tryb
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA.read_text(encoding="utf-8"))
    _migrate(con)
    from riskminer import sector  # import w funkcji: sector czyta konfigurację
    sector.register(con)
    return con


def upsert_source(con: sqlite3.Connection, kind: str, ref: str, url: str | None) -> int:
    con.execute(
        "INSERT INTO source(kind, ref, url, fetched_at) VALUES (?,?,?,?) "
        "ON CONFLICT(kind, ref) DO UPDATE SET url=excluded.url, fetched_at=excluded.fetched_at",
        (kind, ref, url, now()),
    )
    return con.execute("SELECT id FROM source WHERE kind=? AND ref=?", (kind, ref)).fetchone()[0]


def upsert(con: sqlite3.Connection, table: str, key_cols: tuple[str, ...], row: dict) -> int:
    """Wstaw albo zaktualizuj rekord po kluczu naturalnym; puste wartości nie nadpisują istniejących."""
    cols = list(row)
    placeholders = ",".join("?" for _ in cols)
    updates = ",".join(
        f"{c}=COALESCE(excluded.{c}, {table}.{c})" for c in cols if c not in key_cols
    ) or f"{key_cols[0]}=excluded.{key_cols[0]}"
    con.execute(
        f"INSERT INTO {table}({','.join(cols)}) VALUES ({placeholders}) "
        f"ON CONFLICT({','.join(key_cols)}) DO UPDATE SET {updates}",
        [row[c] for c in cols],
    )
    where = " AND ".join(f"{c}=?" for c in key_cols)
    return con.execute(f"SELECT id FROM {table} WHERE {where}", [row[c] for c in key_cols]).fetchone()[0]


def log_op(con: sqlite3.Connection, source: str, op: str, detail: dict) -> None:
    con.execute(
        "INSERT INTO ops_log(at, source, op, detail_json) VALUES (?,?,?,?)",
        (now(), source, op, json.dumps(detail, ensure_ascii=False)),
    )
