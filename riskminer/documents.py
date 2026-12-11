"""Dokumenty PDF (z warstwą tekstową) i DOCX: tekst ze stroną, zdarzenia ryzyka z cytatem i odwołaniem.

- PDF: tekst strona po stronie (pypdf); strona bez tekstu jest zgłaszana jako „skan, wymaga OCR”.
- DOCX: akapity i tabele (python-docx); DOCX nie ma stron, więc odwołanie to numer akapitu.
- Plik jest rejestrowany jako źródło (rodzaj, nazwa, data) i dokument (SHA-256, liczba stron);
  ten sam plik wgrany drugi raz nie dubluje danych.
- Zdarzenia: te same reguły katalogu co dla ogłoszeń BZP, zdanie po zdaniu, ze statusem „do decyzji eksperta”.
"""
from __future__ import annotations

import hashlib
import io
import re
import sqlite3
from pathlib import Path

from riskminer import db, risk

MIN_PAGE_TEXT = 30  # mniej znaków na stronie PDF = prawdopodobnie skan
_SENT = re.compile(r"(?<=[.;!?])\s+|\n{2,}")


def extract(name: str, data: bytes) -> dict:
    """{'kind': 'pdf'|'docx'|'txt', 'units': [(odwołanie, tekst)], 'scanned': [strony bez tekstu]}."""
    low = name.lower()
    if low.endswith(".pdf"):
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        units, scanned = [], []
        for i, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if len(text) < MIN_PAGE_TEXT:
                scanned.append(i)
            units.append((f"str. {i}", text))
        return {"kind": "pdf", "units": units, "scanned": scanned, "pages": len(reader.pages)}
    if low.endswith(".docx"):
        from docx import Document
        doc = Document(io.BytesIO(data))
        paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for t in doc.tables:
            for row in t.rows:
                cells = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                if cells:
                    paras.append(cells)
        return {"kind": "docx", "units": [(f"akapit {i}", p) for i, p in enumerate(paras, start=1)],
                "scanned": [], "pages": None}
    if low.endswith((".txt", ".md")):
        text = data.decode("utf-8", errors="replace")
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        return {"kind": "txt", "units": [(f"akapit {i}", p) for i, p in enumerate(paras, start=1)],
                "scanned": [], "pages": None}
    raise ValueError(f"nieobsługiwany format pliku: {name} (obsługiwane: PDF, DOCX, TXT)")


def findings(units: list[tuple[str, str]], categories: list) -> list[dict]:
    """Zdania pasujące do kategorii katalogu: jedno najlepsze zdanie na kategorię i stronę/akapit."""
    out = []
    for ref, text in units:
        for m in risk.classify_text(text, categories):
            out.append({"kind": "source", "category": m["code"], "quote": m["quote"], "ref": ref,
                        "hits": m["hits"], "confidence": m["confidence"], "mitigation": m["mitigation"]})
    return out


def text_of(units: list[tuple[str, str]]) -> str:
    return "\n".join(t for _, t in units)


def register(con: sqlite3.Connection, name: str, data: bytes, contract_id: int | None = None,
             project_id: int | None = None) -> dict:
    """Zapisz dokument i jego zdarzenia; przy pliku dołączonym do umowy zdarzenia trafiają do panelu eksperta."""
    sha = hashlib.sha256(data).hexdigest()
    parsed = extract(name, data)  # błąd odczytu przed jakimkolwiek zapisem
    try:
        src = db.upsert_source(con, parsed["kind"], f"{Path(name).name} · {sha[:12]}", None)
        row = con.execute("SELECT id FROM document WHERE sha256=?", (sha,)).fetchone()
        if row:
            doc_id, duplicate = row[0], True
        else:
            cur = con.execute("INSERT INTO document(project_id, filename, mime, pages, sha256, source_id) VALUES (?,?,?,?,?,?)",
                              (project_id, Path(name).name, parsed["kind"], parsed["pages"], sha, src))
            doc_id, duplicate = cur.lastrowid, False
        found = findings(parsed["units"], risk._categories(con))
        added = 0
        # zdarzenia raz na parę (umowa, dokument): ten sam plik można dołączyć do kolejnej umowy
        linked = contract_id and con.execute("SELECT 1 FROM risk_event WHERE contract_id=? AND document_id=?",
                                             (contract_id, doc_id)).fetchone()
        if contract_id and not linked:
            for f in found:
                con.execute("""INSERT INTO risk_event(contract_id, document_id, category_code, mitigation, evidence_quote,
                               evidence_ref, method, confidence, source_id) VALUES (?,?,?,?,?,?,?,?,?)""",
                            (contract_id, doc_id, f["category"], f["mitigation"], f["quote"],
                             f"{Path(name).name}, {f['ref']}", "rule", f["confidence"], src))
                added += 1
        db.log_op(con, parsed["kind"], "document", {"file": Path(name).name, "sha256": sha, "contract_id": contract_id,
                                                    "findings": len(found), "duplicate": duplicate})
        con.commit()
    except Exception:
        con.rollback()  # bez otwartej transakcji na wspólnym połączeniu
        raise
    return {"document_id": doc_id, "duplicate": duplicate, "kind": parsed["kind"], "pages": parsed["pages"],
            "units": len(parsed["units"]), "scanned_pages": parsed["scanned"], "findings": found,
            "events_added": added, "text": text_of(parsed["units"])}
