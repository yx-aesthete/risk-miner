"""Wiersz poleceń Risk Minera: python -m riskminer <polecenie>."""
from __future__ import annotations

import argparse
import datetime as dt
import json

from pathlib import Path

from riskminer import analysis, backtest, db, enrich, export, ingest, projects, risk, ted_ingest
from riskminer.config import CONFIG_DIR, load_config, resolve


def main() -> None:
    cfg = load_config()
    ap = argparse.ArgumentParser(prog="riskminer")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_ing = sub.add_parser("ingest", help="pobierz ogłoszenia BZP sektora i zbuduj bazę")
    p_ing.add_argument("--from", dest="date_from", default=cfg["ingest"]["date_from"])
    p_ing.add_argument("--to", dest="date_to", default=cfg["ingest"]["date_to"])
    p_ted = sub.add_parser("ted", help="pobierz ogłoszenia TED sektora i połącz je z postępowaniami")
    p_ted.add_argument("--from", dest="date_from", default=cfg["ingest"]["date_from"])
    p_ted.add_argument("--to", dest="date_to", default=cfg["ingest"]["date_to"])
    sub.add_parser("analyze", help="wykryj zdarzenia ryzyka (reguły) dla wszystkich umów")
    p_en = sub.add_parser("enrich", help="dociągnij ogłoszenia, na które wskazują zapisane ogłoszenia, i zweryfikuj powiązania")
    p_en.add_argument("--limit", type=int, default=None)
    p_pr = sub.add_parser("projects", help="wczytaj projekty z .xls/.xlsx/.csv i dopasuj je do postępowań BZP")
    p_pr.add_argument("file")
    p_bt = sub.add_parser("backtest", help="dowód na historii: flaga w dniu podpisania kontra fakt z ogłoszenia o wykonaniu")
    p_bt.add_argument("--mode", choices=("loo", "time"), default="loo")
    sub.add_parser("links", help="raport łączeń: poprawne / niepewne / błędne")
    p_new = sub.add_parser("new", help="analiza nowej inwestycji z opisu")
    p_new.add_argument("text")
    p_exp = sub.add_parser("export", help="eksport wszystkich rekordów do CSV i JSON")
    p_exp.add_argument("--out", default="data/export")
    p_mon = sub.add_parser("monitor", help="umowy w toku: pobierz ostatnie ogłoszenia i wystaw alerty o istotnych zmianach")
    p_mon.add_argument("--days", type=int, default=7)
    p_mon.add_argument("--no-fetch", action="store_true", help="bez pobierania, tylko ocena zmian już w bazie")
    p_llm = sub.add_parser("model-classify", help="opcjonalnie: model językowy proponuje kategorie dla zmian bez kategorii")
    p_llm.add_argument("--base-url", default=cfg["model"].get("base_url") or "http://127.0.0.1:11434/v1")
    p_llm.add_argument("--name", default=cfg["model"].get("name") or "gemma3:4b")
    p_llm.add_argument("--limit", type=int, default=60)
    p_demo = sub.add_parser("demo", help="wczytaj migawkę bazy (BZP I–VI 2025) do pokazu, bez pobierania")
    p_demo.add_argument("--force", action="store_true", help="zastąp bazę, która ma już dane")
    args = ap.parse_args()

    if args.cmd == "demo":  # przed otwarciem bazy: plik może zostać zastąpiony
        from riskminer import demo
        print(json.dumps(demo.restore(resolve(cfg["data"]["db_path"]), args.force), ensure_ascii=False, indent=2))
        return
    con = db.connect(resolve(cfg["data"]["db_path"]))
    if args.cmd == "ingest":
        sector = ingest.load_sector(CONFIG_DIR / "sectors" / f"{cfg['data']['sector']}.json")
        stats = ingest.run(con, sector, dt.date.fromisoformat(args.date_from),
                           dt.date.fromisoformat(args.date_to), resolve(cfg["data"]["cache_dir"]))
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    elif args.cmd == "ted":
        sector = ingest.load_sector(CONFIG_DIR / "sectors" / f"{cfg['data']['sector']}.json")
        print(json.dumps(ted_ingest.run(con, sector, dt.date.fromisoformat(args.date_from),
                                        dt.date.fromisoformat(args.date_to), resolve(cfg["data"]["cache_dir"])),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "analyze":
        sector = cfg["data"]["sector"]
        risk.load_catalog(con, CONFIG_DIR / "catalog" / f"{sector}_start.json", sector)
        print(json.dumps(risk.analyze_all(con), ensure_ascii=False, indent=2))
    elif args.cmd == "enrich":
        print(json.dumps(enrich.run(con, resolve(cfg["data"]["cache_dir"]), args.limit), ensure_ascii=False, indent=2))
    elif args.cmd == "projects":
        res = projects.import_file(con, Path(args.file), cfg["data"]["sector"])
        res["matching"] = projects.match_all(con)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "backtest":
        print(json.dumps(backtest.run(con, args.mode)["metrics"], ensure_ascii=False, indent=2))
    elif args.cmd == "links":
        print(json.dumps(enrich.link_report(con), ensure_ascii=False, indent=2))
    elif args.cmd == "new":
        print(json.dumps(analysis.analyze_new(con, args.text), ensure_ascii=False, indent=2))
    elif args.cmd == "monitor":
        from riskminer import monitor
        sector = ingest.load_sector(CONFIG_DIR / "sectors" / f"{cfg['data']['sector']}.json")
        print(json.dumps(monitor.run(con, sector, resolve(cfg["data"]["cache_dir"]), args.days, not args.no_fetch),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "model-classify":
        from riskminer import llm
        print(json.dumps(llm.classify(con, args.base_url, args.name, args.limit, cfg["model"].get("api_key_env")),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "export":
        print(json.dumps(export.export_all(con, resolve(args.out)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

