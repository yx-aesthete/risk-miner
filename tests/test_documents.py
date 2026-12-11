import io

from riskminer import analysis, db, documents, risk
from riskminer.config import CONFIG_DIR
from tests.pdfmini import make_pdf


def _con(tmp_path):
    con = db.connect(tmp_path / "t.sqlite")
    risk.load_catalog(con, CONFIG_DIR / "catalog" / "wodkan_start.json", "wodkan")
    return con


def test_pdf_pages_and_scan_detection():
    pdf = make_pdf(["Protokol z narady budowy nr 3.", "", "Wykonawca zglasza kolizje z niezinwentaryzowanym uzbrojeniem."])
    parsed = documents.extract("p.pdf", pdf)
    assert parsed["kind"] == "pdf" and parsed["pages"] == 3
    assert parsed["scanned"] == [2]
    assert "uzbrojeniem" in parsed["units"][2][1]


def test_docx_findings_have_paragraph_refs(tmp_path):
    from docx import Document
    d = Document()
    d.add_paragraph("Aneks nr 2 do umowy.")
    d.add_paragraph("Z powodu niekorzystnych warunków atmosferycznych przedłuża się termin o 30 dni.")
    buf = io.BytesIO(); d.save(buf)
    con = _con(tmp_path)
    con.execute("INSERT INTO procedure(id, ocid, title) VALUES (1,'o','Budowa kanalizacji')")
    con.execute("INSERT INTO contract(id, procedure_id, contract_key) VALUES (1,1,'k')")
    r = documents.register(con, "aneks.docx", buf.getvalue(), contract_id=1)
    cats = {f["category"]: f["ref"] for f in r["findings"]}
    assert "POGODA" in cats and cats["POGODA"] == "akapit 2"
    ev = con.execute("SELECT evidence_ref, status, document_id FROM risk_event WHERE category_code='POGODA'").fetchone()
    assert ev[0] == "aneks.docx, akapit 2" and ev[1] == "proposed" and ev[2] == r["document_id"]
    # ten sam plik drugi raz: bez duplikatów
    again = documents.register(con, "aneks.docx", buf.getvalue(), contract_id=1)
    assert again["duplicate"] and again["events_added"] == 0
    # ten sam plik dołączony do innej umowy: zdarzenia dla tej umowy
    con.execute("INSERT INTO contract(id, procedure_id, contract_key) VALUES (2,1,'k2')")
    other = documents.register(con, "aneks.docx", buf.getvalue(), contract_id=2)
    assert other["duplicate"] and other["events_added"] == r["events_added"]
    con.execute("DELETE FROM risk_event WHERE contract_id=2")
    # ponowna analiza ogłoszeń nie kasuje zdarzeń z dokumentu
    risk.analyze_contract(con, 1)
    assert con.execute("SELECT COUNT(*) FROM risk_event WHERE document_id IS NOT NULL").fetchone()[0] == r["events_added"]


def test_new_investment_from_document(tmp_path):
    con = _con(tmp_path)
    pdf = make_pdf(["Program funkcjonalno-uzytkowy. Budowa kanalizacji sanitarnej 5 km, wartosc 4 mln zl.",
                    "Na trasie wystepuja grunty nienosne i wysoki poziom wod gruntowych."])
    doc = documents.register(con, "pfu.pdf", pdf)
    res = analysis.analyze_new(con, "", doc)
    assert res["features"]["values"]["value_pln"] == 4e6
    issues = res["document"]["issues"]
    assert any(i["category"] == "WARUNKI_GRUNT" and i["ref"] == "str. 2" for i in issues)
