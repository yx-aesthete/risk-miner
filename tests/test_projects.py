from pathlib import Path

from riskminer import db, projects

CSV = Path(__file__).parents[1] / "data" / "input" / "projekty-demo.csv"


def _con(tmp_path):
    con = db.connect(tmp_path / "t.sqlite")
    src = db.upsert_source(con, "bzp", "x", None)
    for i, (title, nip, city) in enumerate([
        ("Rozbudowa sieci wodociągowo kanalizacyjnej na terenie Gminy Ksawerów", "7311911233", "Ksawerów"),
        ("Budowa kanalizacji sanitarnej oraz wodociągowej w Bojanowie ul. Czereśniowa", "6991865826", "Bojanowo"),
        ("Budowa ulic Westy i Posejdona w Gdyni", "5862312326", "Gdynia"),
        ("Przebudowa nawierzchni ulicy Słonecznej w Ksawerowie", "7311911233", "Ksawerów"),  # ten sam NIP, inny projekt
    ]):
        con.execute("INSERT INTO procedure(ocid,title,buyer_nip,buyer_city,source_id) VALUES (?,?,?,?,?)",
                    (f"ocds-{i}", title, nip, city, src))
    return con


def test_nip_checksum():
    assert projects.nip_valid("7311911233")
    assert not projects.nip_valid("6991865827")
    assert projects.normalize_nip("731-191-12-33") == "7311911233"


def test_parse_value():
    assert projects.parse_value("16 200 000,00") == 16_200_000.0
    assert projects.parse_value("ok. 400 tys.") is None


def test_import_reports_issues_and_matches(tmp_path):
    con = _con(tmp_path)
    res = projects.import_file(con, CSV, "wodkan")
    assert res["imported"] == 7
    text = " ".join(i["issue"] for i in res["issues"])
    assert "sumę kontrolną" in text and "brak NIP" in text and "powtórzony" in text and "nieczytelna" in text
    stats = projects.match_all(con)
    links = con.execute("""SELECT pr.cst_number, l.method, l.confidence, pc.buyer_city, pc.title FROM link l
                           JOIN project pr ON pr.id=l.from_id JOIN procedure pc ON pc.id=l.to_id
                           WHERE l.from_kind='project'""").fetchall()
    by = {(r[0], r[3]): r for r in links}
    assert by[("DEMO-01", "Ksawerów")][1] == "id:nip" and by[("DEMO-01", "Ksawerów")][2] >= 0.8
    # zły NIP → tylko dopasowanie przybliżone, pewność ograniczona
    assert by[("DEMO-03", "Bojanowo")][1] == "fuzzy" and by[("DEMO-03", "Bojanowo")][2] <= 0.8
    assert not any(r[3] == "Gdynia" for r in links)
    assert not any("Słonecznej" in r[4] for r in links)  # sam zgodny NIP przy innej treści nie wystarcza
    assert "DEMO-07" in stats["unmatched"]
    # ponowne uruchomienie nie dubluje
    projects.import_file(con, CSV, "wodkan")
    assert con.execute("SELECT COUNT(*) FROM project").fetchone()[0] == 7
