"""Import rekordów projektów (.xls/.xlsx/.csv) i automatyczne dopasowanie projekt ↔ postępowanie BZP.

Opis zadania pkt 3: baza powstaje z dostarczonych rekordów (.xls) i danych ze źródeł publicznych.
Pkt 5: najpierw identyfikatory (NIP beneficjenta = NIP zamawiającego), dopiero potem dopasowanie
przybliżone (treść tytułu, miejscowość), zawsze z podstawą i poziomem pewności.
Błędy i braki w rekordach wejściowych system sam wykazuje (lista `issues`), nie przemilcza ich.
"""
from __future__ import annotations

import csv
import math
import re
import sqlite3
from collections import Counter
from pathlib import Path

from riskminer import db
from riskminer.analysis import stems

# Nagłówki kolumn spotykane w zestawieniach projektów (CST2021, SL2014, wykazy beneficjentów).
# Klucz: pole w bazie; wartość: fragmenty nagłówka po normalizacji (małe litery, bez spacji i znaków).
COLUMNS = {
    "cst_number": ("numerprojektu", "numerumowy", "cst", "nrprojektu", "identyfikator"),
    "title": ("tytuł", "tytulprojektu", "nazwaprojektu", "tytułprojektu", "nazwa"),
    "beneficiary": ("beneficjent", "nazwabeneficjenta", "wnioskodawca"),
    "beneficiary_nip": ("nip",),
    "location": ("miejsce", "lokalizacja", "miejscowość", "gmina", "powiat"),
    "total_value": ("wartośćogółem", "wartośćprojektu", "całkowitawartość", "wartość"),
    "start_date": ("datarozpoczęcia", "początek", "rozpoczęcie"),
    "end_date": ("datazakończenia", "koniec", "zakończenie"),
    "status": ("status",),
}
NIP_WEIGHTS = (6, 5, 7, 2, 3, 4, 5, 6, 7)
NIP_BASE = 0.35         # sam zgodny NIP bez wspólnej treści: poniżej progu propozycji
FUZZY_MIN = 0.35        # poniżej tej pewności nie proponujemy powiązania
TEXT_W, CITY_W = 0.75, 0.25
TEXT_ONLY_MAX = 0.45    # bez NIP i bez zgodnej miejscowości: najwyżej „niepewne”
IDF_UNKNOWN = 3.0
SURE_MIN = 0.5         # od tej pewności powiązanie uznajemy za prawdopodobne
KEEP_WITHIN = 0.3       # odrzuć kandydatów dużo słabszych od najlepszego


def _norm_header(h: str) -> str:
    return re.sub(r"[^a-ząćęłńóśźż0-9]", "", str(h or "").lower())


def map_columns(headers: list[str]) -> dict[str, int]:
    """Przypisanie kolumn pliku do pól bazy po nagłówkach (pierwsze trafienie wygrywa)."""
    out: dict[str, int] = {}
    norm = [_norm_header(h) for h in headers]
    for field, keys in COLUMNS.items():
        for i, h in enumerate(norm):
            if i not in out.values() and any(k in h for k in keys):
                out[field] = i
                break
    return out


def nip_valid(nip: str) -> bool:
    if not re.fullmatch(r"\d{10}", nip or ""):
        return False
    return sum(int(d) * w for d, w in zip(nip, NIP_WEIGHTS)) % 11 == int(nip[9])


def normalize_nip(raw) -> str:
    return re.sub(r"\D", "", str(raw or ""))


def parse_value(raw) -> float | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).replace("\xa0", "").replace(" ", "").replace("zł", "").replace("PLN", "")
    if "," in s and "." in s:
        s = s.replace(".", "")
    s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def read_rows(path: Path) -> list[list]:
    """Wiersze pliku jako listy (pierwszy wiersz to nagłówki)."""
    suf = path.suffix.lower()
    if suf == ".csv":
        text = path.read_text(encoding="utf-8-sig")
        dialect = csv.Sniffer().sniff(text[:2048], delimiters=";,\t")
        return [r for r in csv.reader(text.splitlines(), dialect) if any(c.strip() for c in r)]
    if suf == ".xls":
        import xlrd
        sh = xlrd.open_workbook(str(path)).sheet_by_index(0)
        return [sh.row_values(i) for i in range(sh.nrows)]
    if suf == ".xlsx":
        import openpyxl
        ws = openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets[0]
        return [list(r) for r in ws.iter_rows(values_only=True) if any(c not in (None, "") for c in r)]
    raise ValueError(f"Nieobsługiwany format pliku: {path.name} (obsługiwane: .xls, .xlsx, .csv)")


def import_file(con: sqlite3.Connection, path: Path, sector: str) -> dict:
    """Wczytaj projekty, zapisz z identyfikowalnością i wykaż problemy w danych."""
    rows = read_rows(path)
    if not rows:
        return {"imported": 0, "issues": [{"row": 0, "issue": "plik jest pusty"}], "columns": {}}
    cols = map_columns([str(h) for h in rows[0]])
    issues: list[dict] = []
    for need in ("title",):
        if need not in cols:
            issues.append({"row": 1, "issue": f"brak kolumny z polem „{need}”, nagłówki: {rows[0]}"})
            return {"imported": 0, "issues": issues, "columns": cols}
    src = db.upsert_source(con, "xls", path.name, None)
    con.execute("INSERT OR IGNORE INTO sector(code, name, config_json) VALUES (?,?,'{}')", (sector, sector))
    seen: Counter = Counter()
    imported = 0
    for n, r in enumerate(rows[1:], start=2):
        get = lambda f: (r[cols[f]] if f in cols and cols[f] < len(r) else None)  # noqa: E731
        title = str(get("title") or "").strip()
        if not title:
            issues.append({"row": n, "issue": "pusty tytuł projektu, wiersz pominięty"})
            continue
        nip = normalize_nip(get("beneficiary_nip"))
        if nip and not nip_valid(nip):
            issues.append({"row": n, "issue": f"NIP {nip} ma błędną sumę kontrolną, łączenie tylko po treści"})
            nip = ""
        elif not nip:
            issues.append({"row": n, "issue": "brak NIP beneficjenta, łączenie tylko po treści"})
        cst = str(get("cst_number") or "").strip() or f"{path.name}#{n}"
        seen[cst] += 1
        if seen[cst] > 1:
            issues.append({"row": n, "issue": f"powtórzony numer projektu {cst}, zapisany jako osobny rekord"})
            cst = f"{cst}#dup{seen[cst]}"
        raw_value = get("total_value")
        value = parse_value(raw_value)
        if raw_value not in (None, "") and value is None:
            issues.append({"row": n, "issue": f"nieczytelna wartość „{raw_value}”"})
        db.upsert(con, "project", ("cst_number",), {
            "sector_code": sector, "cst_number": cst, "title": title,
            "beneficiary": str(get("beneficiary") or "").strip() or None,
            "beneficiary_nip": nip or None,
            "location": str(get("location") or "").strip() or None,
            "total_value": value,
            "start_date": str(get("start_date") or "").strip() or None,
            "end_date": str(get("end_date") or "").strip() or None,
            "status": str(get("status") or "").strip() or None,
            "source_id": src,
        })
        imported += 1
    db.log_op(con, "xls", "import", {"file": path.name, "imported": imported, "issues": len(issues)})
    con.commit()
    return {"imported": imported, "issues": issues, "columns": cols}


def idf_from(titles: list[str]) -> dict[str, float]:
    """Waga rdzenia: słowa typowe dla sektora („budowa”, „kanalizacja”) mało mówią o konkretnym projekcie."""
    df = Counter(st for t in titles for st in set(stems(t)))
    n = max(len(titles), 1)
    return {st: math.log((n + 1) / (c + 0.5)) for st, c in df.items()}


def _overlap(a: list[str], b: list[str], idf: dict[str, float]) -> tuple[float, list[str]]:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0, []
    w = lambda xs: sum(idf.get(x, IDF_UNKNOWN) for x in xs)  # noqa: E731
    common = sorted(sa & sb, key=lambda x: -idf.get(x, IDF_UNKNOWN))
    return min(1.0, w(common) / min(w(sa), w(sb))), common


def score(project: sqlite3.Row, proc: sqlite3.Row, idf: dict[str, float] | None = None) -> dict | None:
    """Pewność powiązania projekt → postępowanie z czytelną podstawą."""
    # słowa miejscowości i beneficjenta nie świadczą o treści (miejscowość liczy się osobno, NIP też)
    place = set(stems(f"{project['location'] or ''} {project['beneficiary'] or ''} {proc['buyer_city'] or ''}"))
    text, common = _overlap([w for w in stems(project["title"]) if w not in place],
                            [w for w in stems(proc["title"]) if w not in place], idf or {})
    loc = (project["location"] or project["beneficiary"] or "").lower()
    city = (proc["buyer_city"] or "").lower()
    city_hit = bool(city) and city[:5] in loc
    same_nip = bool(project["beneficiary_nip"]) and project["beneficiary_nip"] == proc["buyer_nip"]
    if same_nip:
        # ten sam zamawiający prowadzi wiele postępowań: NIP zawęża, o pewności decyduje treść
        conf, method = min(1.0, NIP_BASE + (1 - NIP_BASE) * text), "id:nip"
    elif city_hit:
        conf, method = 0.8 * (TEXT_W * text + CITY_W), "fuzzy"  # bez identyfikatora najwyżej 0,8
    else:
        conf, method = TEXT_ONLY_MAX * text, "fuzzy"  # sama treść, inna miejscowość: zwykle inny projekt
    if conf < FUZZY_MIN:
        return None
    basis = (f"NIP beneficjenta {'zgodny' if same_nip else 'niezgodny lub brak'}; "
             f"wspólne rdzenie tytułu bez nazw miejsc {len(common)} ({', '.join(common[:6]) or '—'}), zgodność {text:.0%}; "
             f"miejscowość zamawiającego {proc['buyer_city'] or '—'} {'zgodna' if city_hit else 'niezgodna'}")
    return {"confidence": round(conf, 3), "method": method, "basis": basis}


def match_all(con: sqlite3.Connection, per_project: int = 5) -> dict:
    """Dla każdego projektu propozycje powiązań z postępowaniami (do zatwierdzenia przez eksperta)."""
    procs = con.execute("SELECT id, title, buyer_nip, buyer_city FROM procedure").fetchall()
    idf = idf_from([p["title"] or "" for p in procs])
    stats = {"projects": 0, "links": 0, "unmatched": []}
    for p in con.execute("SELECT * FROM project").fetchall():
        stats["projects"] += 1
        # nowe dopasowanie zastępuje stare propozycje; decyzje eksperta (zatwierdzone, odrzucone) zostają
        con.execute("DELETE FROM link WHERE from_kind='project' AND from_id=? AND status='proposed'", (p["id"],))
        cands = [(pr, s) for pr in procs if (s := score(p, pr, idf))]
        cands.sort(key=lambda x: -x[1]["confidence"])
        if cands:
            best = cands[0][1]["confidence"]
            cands = [c for c in cands if c[1]["confidence"] >= best - KEEP_WITHIN]
        if not cands or cands[0][1]["confidence"] < SURE_MIN:
            stats["unmatched"].append(p["cst_number"])  # brak powiązania albo tylko niepewne: do eksperta
        for pr, s in cands[:per_project]:
            db.upsert(con, "link", ("from_kind", "from_id", "to_kind", "to_id"), {
                "from_kind": "project", "from_id": p["id"], "to_kind": "procedure", "to_id": pr["id"], **s})
            stats["links"] += 1
    con.commit()
    return stats
