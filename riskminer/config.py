"""Konfiguracja z config/config.toml (albo przykładowej, gdy brak własnej)."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"


def load_config() -> dict:
    path = CONFIG_DIR / "config.toml"
    if not path.exists():
        path = CONFIG_DIR / "config.example.toml"
    with path.open("rb") as fh:
        cfg = tomllib.load(fh)
    cfg["_path"] = str(path)
    if os.environ.get("RISKMINER_SECTOR"):  # inny sektor = inny plik sektora i katalogu, osobna baza
        sector = os.environ["RISKMINER_SECTOR"]
        if not (CONFIG_DIR / "sectors" / f"{sector}.json").exists():
            raise SystemExit(f"Brak pliku sektora config/sectors/{sector}.json")
        if sector != cfg["data"]["sector"]:
            cfg["data"]["db_path"] = str(Path(cfg["data"]["db_path"]).with_name(f"riskminer-{sector}.sqlite"))
        cfg["data"]["sector"] = sector
    if os.environ.get("RISKMINER_DB"):  # osobna baza, np. kopia do testów albo demo
        cfg["data"]["db_path"] = os.environ["RISKMINER_DB"]
    return cfg


def resolve(rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else ROOT / p
