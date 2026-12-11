"""Risk Miner: interfejs (uruchomienie: uv run streamlit run app.py)."""
from __future__ import annotations

import datetime as dt
import html
import json

import pandas as pd
import streamlit as st

import tempfile
from pathlib import Path

from riskminer import analysis, backtest, db, documents, enrich, export, ingest, monitor, projects, report, review, risk, ted_ingest
from riskminer.config import CONFIG_DIR, load_config, resolve

KIND_LABEL = {"source": "🟦 dane źródłowe", "calc": "🟩 obliczenie", "model": "🟧 wniosek modelu"}


def pl(v: float) -> str:
    """Liczba z polskim przecinkiem dziesiętnym (52.2 → „52,2”)."""
    return f"{v:.1f}".replace(".", ",")
STATUS_PL = {"proposed": "do przeglądu", "approved": "zatwierdzone", "corrected": "poprawione", "rejected": "odrzucone"}

st.set_page_config(page_title="Risk Miner", layout="wide")
cfg = load_config()
SECTOR = cfg["data"]["sector"]


@st.cache_resource
def get_con():
    con = db.connect(resolve(cfg["data"]["db_path"]))
    risk.load_catalog(con, CONFIG_DIR / "catalog" / f"{SECTOR}_start.json", SECTOR)
    return con


con = get_con()


def df(sql: str, params: tuple = ()) -> pd.DataFrame:
    return pd.read_sql_query(sql, con, params=params)


st.title("Risk Miner")
SECTOR_NAME = json.loads((CONFIG_DIR / "sectors" / f"{SECTOR}.json").read_text(encoding="utf-8"))["name"]
N_MODEL = con.execute("SELECT COUNT(*) FROM risk_event WHERE method='model' AND status='proposed'").fetchone()[0]
MODEL_INFO = (f"model językowy: {cfg['model']['name'] or cfg['model']['provider']}" if cfg["model"]["provider"] != "none"
              else "model językowy: wyłączony w tej konfiguracji")
if N_MODEL:
    MODEL_INFO += f" · w bazie {N_MODEL} wniosków modelu do decyzji eksperta"
st.caption(f"Baza doświadczeń inwestycji · sektor: {SECTOR_NAME} · z publicznych ogłoszeń BZP i TED · {MODEL_INFO} · "
           f"dane przetwarzane: {cfg['model']['data_location']} · legenda: " + " · ".join(KIND_LABEL.values()))

tab_new, tab_proof, tab_expert, tab_cases, tab_mon, tab_feed = st.tabs(
    ["Nowa inwestycja", "Dowód na historii", "Panel eksperta", "Baza przypadków", "Monitorowanie", "Zasilanie danych"])

# --- Nowa inwestycja -------------------------------------------------------------------------
with tab_new:
    text = st.text_area("Opisz planowaną inwestycję (zakres, długość sieci, wartość, czas realizacji)", height=110,
                        value="Budowa sieci kanalizacji sanitarnej grawitacyjno-tłocznej o długości 8,5 km z "
                              "przepompowniami ścieków w gminie wiejskiej, wartość ok. 6 mln zł, realizacja 18 miesięcy")
    up = st.file_uploader("albo dołącz dokumenty wstępne (PDF z warstwą tekstową, DOCX)", type=["pdf", "docx", "txt"],
                          key="new_doc")
    if st.button("Analizuj", type="primary") and (text.strip() or up):
        doc = None
        if up is not None:
            try:
                doc = documents.register(con, up.name, up.getvalue())
            except Exception as exc:  # uszkodzony plik nie może zatrzymać analizy opisu
                st.error(f"Nie udało się odczytać pliku {up.name}: {exc}")
        st.session_state["result"] = analysis.analyze_new(con, text, doc)
    res = st.session_state.get("result")
    if res:
        fc = res["forecast"]
        dres = res.get("document")
        if dres:
            st.subheader("Zagadnienia z dokumentu " + KIND_LABEL["source"])
            if dres["scanned_pages"]:
                st.warning(f"Strony bez warstwy tekstowej (skan, wymaga OCR): {', '.join(map(str, dres['scanned_pages']))}")
            if dres["issues"]:
                st.dataframe(pd.DataFrame(dres["issues"])[["category", "ref", "quote", "confidence"]].rename(columns={
                    "category": "kategoria", "ref": "miejsce", "quote": "fragment", "confidence": "pewność"}),
                    hide_index=True, width="stretch")
            else:
                st.caption("W dokumencie nie znaleziono fragmentów pasujących do katalogu zdarzeń.")
        st.subheader("Prognoza z grupy porównawczej " + KIND_LABEL["calc"])
        c1, c2, c3 = st.columns(3)
        ds = fc["delay_share"]
        c1.metric("Umowy po terminie", f"{pl(ds['pct'])}%" if ds["pct"] is not None else "brak danych",
                  help="odsetek podobnych umów wykonanych po pierwotnym terminie (pkt 5.3 ogłoszenia o wykonaniu)")
        c1.caption(f"{ds['late']} z {ds['n']} umów")
        cq = fc["cost_delta_pct"]
        if cq and "p50" in cq:
            sgn = lambda v: ("+" if v >= 0 else "−") + pl(abs(v))  # noqa: E731
            c2.metric("Odchylenie kosztu (mediana)", f"{sgn(cq['p50'])}%")
            c2.caption(f"przedział p10–p90: {sgn(cq['p10'])}% … {sgn(cq['p90'])}% · n = {cq['n']}")
        else:
            c2.metric("Odchylenie kosztu", "za mała próba")
        c3.metric("Wyłączone z prognozy", fc["excluded_suspect"], help="umowy z podejrzanym błędem w danych źródłowych")
        st.info(f"Niepewność: {fc['uncertainty']}.")
        with st.expander("Jak czytać ten wynik"):
            st.markdown(
                "- **n** to liczba umów, z których policzono daną liczbę. Im mniejsze n, tym ostrożniej.\n"
                "- **p10–p90** to przedział, w którym mieściło się 80% podobnych przypadków; **mediana** to wartość środkowa.\n"
                "- **Ryzyko opóźnienia (model)** to ocena z cech znanych przy podpisaniu, sprawdzona na historii "
                "(zakładka „Dowód na historii”). To sygnał do ustawienia buforów i rezerw, nie wyrok.\n"
                "- Oznaczenia: 🟦 dane źródłowe (cytat z ogłoszenia lub dokumentu), 🟩 obliczenie, 🟧 wniosek modelu "
                "(zawsze do decyzji eksperta).")

        plan = res.get("plan") or {}
        st.subheader("Ocena harmonogramu i kosztorysu " + KIND_LABEL["calc"])
        c1, c2, c3 = st.columns(3)
        rk, sc, co = plan.get("risk"), plan.get("schedule"), plan.get("cost")
        if rk:
            c1.metric("Ryzyko opóźnienia (model)", f"{rk['p_late_pct']:.0f}%",
                      delta=f"{rk['p_late_pct'] - rk['base_rate_pct']:+.0f} pp wobec średniej {rk['base_rate_pct']:.0f}%",
                      delta_color="inverse", help=rk["basis"])
            c1.caption("Najbardziej podnosi: " + ", ".join(d["label"] for d in rk["drivers"] if d["effect"] > 0)
                       if any(d["effect"] > 0 for d in rk["drivers"]) else f"n = {rk['n']} zakończonych umów")
        else:
            c1.metric("Ryzyko opóźnienia (model)", "—", help="podaj wartość inwestycji w opisie")
        if sc and "months_p50" in sc:
            c2.metric("Typowy czas dla tej wartości", f"{sc['months_p50']:.0f} mies.",
                      help=f"mediana planowanego czasu umów o wartości {sc['value_band'][0]:,}–{sc['value_band'][1]:,} zł".replace(",", " "))
            c2.caption(f"p25–p75: {sc['months_p25']:.0f}–{sc['months_p75']:.0f} mies. · n = {sc['n']}")
            if sc.get("suggested_months"):
                c3.metric("Czas zalecany", f"{sc['suggested_months']:.0f} mies.",
                          help="przy tym czasie tempo wydatków równa się medianie umów o podobnej wartości wykonanych w terminie")
            ex = sc.get("extensions") or {}
            if ex.get("p50") is not None:
                st.markdown(f"**Przedłużenia terminu** w umowach o podobnej wartości (z ogłoszeń o zmianie): mediana "
                            f"{ex['p50']} dni, p90 {ex['p90']} dni · n = {ex['n']} umów z policzalnym przedłużeniem.")
            if sc.get("plan_months"):
                sh, lo = sc["late_shorter"], sc["late_longer"]
                st.markdown(f"**Twój plan: {sc['plan_months']} mies. — {sc['verdict']}.** Umowy o podobnej wartości z czasem "
                            f"nie dłuższym niż Twój: po terminie {pl(sh['pct'])}% ({sh['late']} z {sh['n']}); z dłuższym: "
                            f"{pl(lo['pct'])}% ({lo['late']} z {lo['n']}).")
            else:
                st.markdown("Podaj w opisie czas realizacji (np. „18 miesięcy”), żeby porównać harmonogram z historią.")
        elif sc:
            c2.metric("Typowy czas dla tej wartości", "za mała próba", help=sc.get("note"))
        if co and "p75" in co:
            st.markdown(f"**Kosztorys:** {co['recommendation']} · w grupie porównawczej {pl(co['share_over'])}% umów "
                        f"przekroczyło wartość umowną (n = {co['n']}).")
        elif co:
            st.caption(f"Kosztorys: {co['note']} (n = {co['n']}).")

        st.subheader("Czerwone flagi i rekomendacje")
        for f in res["flags"]:
            with st.expander(f"⚑ {f['name']}: {f['cases']} z {f['n']} podobnych umów"):
                st.markdown(f"**Rekomendacja** {KIND_LABEL['source']} ({f['recommendation']['basis']}): "
                            f"{f['recommendation']['text']}")
                st.markdown("**Przypadki (źródła):** " + "; ".join(f["evidence"]))

        if res.get("clauses"):
            st.subheader("Propozycje zapisów umownych")
            for c in res["clauses"]:
                st.markdown(f"- {html.escape(c['text'])} {KIND_LABEL[c['kind']]}  \n  "
                            f"<small>podstawa: {html.escape(c['basis'])}</small>", unsafe_allow_html=True)

        st.subheader("Podobne zakończone umowy " + KIND_LABEL["calc"])
        sim = pd.DataFrame(res["similar"])
        if not sim.empty:
            sim["po terminie"] = sim["on_time"].map({0.0: "tak", 1.0: "nie"}).fillna("brak danych")
            sim["cost_delta"] = sim["cost_delta"].map(lambda v: "brak danych" if pd.isna(v) else f"{v:+.1f}")
            sim["uzasadnienie"] = sim["why"].map(lambda w: " · ".join(w))
            st.dataframe(sim[["score", "title", "buyer_name", "value", "po terminie", "cost_delta", "uzasadnienie", "ref"]]
                         .rename(columns={"score": "podobieństwo", "title": "umowa", "buyer_name": "zamawiający",
                                          "value": "wartość [zł]", "cost_delta": "Δ koszt [%]", "ref": "źródło"}),
                         hide_index=True, width="stretch")
        d1, d2 = st.columns(2)
        d1.download_button("Pobierz raport do akt (HTML, drukowalny do PDF)", report.build(text, res),
                           file_name=f"analiza_{res['analysis_id']}.html", mime="text/html")
        d2.download_button("Pobierz wynik (JSON)", json.dumps(res, ensure_ascii=False, indent=1),
                           file_name=f"analiza_{res['analysis_id']}.json", mime="application/json")

# --- Panel eksperta --------------------------------------------------------------------------
with tab_expert:
    reviewer = st.text_input("Ekspert (imię i nazwisko lub inicjały)", value=st.session_state.get("reviewer", ""))
    st.session_state["reviewer"] = reviewer
    status = st.selectbox("Pokaż zdarzenia", list(STATUS_PL), format_func=STATUS_PL.get)
    cats = df("SELECT code, name FROM risk_category WHERE status='approved' ORDER BY name")
    cat_names = dict(zip(cats["code"], cats["name"]))
    events = df("""SELECT e.id, e.category_code, e.confidence, e.method, e.evidence_quote, e.evidence_ref, e.cause,
                          e.effect_cost, e.effect_days, e.effect_basis, p.title FROM risk_event e JOIN contract c ON c.id=e.contract_id
                          JOIN procedure p ON p.id=c.procedure_id WHERE e.status=? AND in_sector(p.title, p.cpv)
                          ORDER BY e.confidence, e.id""", (status,))
    st.caption(f"{len(events)} zdarzeń. Najmniej pewne na górze.")
    for _, e in events.head(30).iterrows():
        with st.container(border=True):
            badge = KIND_LABEL["model"] if e.method == "model" else KIND_LABEL["source"]
            st.markdown(f"**{cat_names.get(e.category_code, e.category_code)}** · pewność {e.confidence:.0%} · "
                        f"metoda: {e.method} {badge} · {e.title[:90]}")
            st.markdown(f"> {e.evidence_quote}\n\nŹródło: `{e.evidence_ref}`")
            if pd.notna(e.effect_days):
                st.caption(f"Skutek: przedłużenie o {int(e.effect_days)} dni ({e.effect_basis}) {KIND_LABEL['calc']}")
            if e.method == "model" and isinstance(e.cause, str):
                st.caption(f"{KIND_LABEL['model']} {e.cause.removeprefix('wniosek modelu ')}")
            if isinstance(e.cause, str) and e.cause.startswith("podobne do wzorca"):
                st.caption(f"Podstawa: {e.cause}")
            c1, c2, c3, c4, c5 = st.columns([1, 1, 2, 1, 1])
            new_cat = c3.selectbox("Kategoria", list(cat_names), index=list(cat_names).index(e.category_code)
                                   if e.category_code in cat_names else 0, format_func=cat_names.get,
                                   key=f"cat{e.id}", label_visibility="collapsed")
            try:
                if c1.button("Zatwierdź", key=f"a{e.id}"):
                    review.decide(con, "risk_event", int(e.id), "approve", reviewer); st.rerun()
                if c2.button("Odrzuć", key=f"r{e.id}"):
                    review.decide(con, "risk_event", int(e.id), "reject", reviewer); st.rerun()
                if c4.button("Popraw", key=f"c{e.id}"):
                    review.decide(con, "risk_event", int(e.id), "correct", reviewer, {"category_code": new_cat})
                    st.rerun()
                if c5.button("Wzorcowe", key=f"x{e.id}", help="wzorzec dla kolejnych analiz: podobne zdania dostaną tę kategorię"):
                    review.decide(con, "risk_event", int(e.id), "mark_exemplary", reviewer, {"status": "approved"})
                    st.rerun()
            except ValueError as err:
                st.error(str(err))

    st.subheader("Powiązania do przeglądu (najmniej pewne na górze)")
    links = df("""SELECT l.id, l.confidence, l.method, l.basis, l.status, l.from_kind, l.from_id,
                         CASE WHEN l.from_kind='project' THEN 'projekt „' || pr.title || '” → postępowanie „' || pc.title || '”'
                              WHEN l.to_kind='procedure' THEN 'ogłoszenie ' || IFNULL(n.number, '') || ' → postępowanie „' || IFNULL(pc.title, '') || '”'
                              ELSE 'ogłoszenie → ogłoszenie' END AS what
                  FROM link l
                  LEFT JOIN project pr ON l.from_kind='project' AND pr.id=l.from_id
                  LEFT JOIN procedure pc ON l.to_kind='procedure' AND pc.id=l.to_id
                  LEFT JOIN notice n ON l.from_kind='notice' AND n.id=l.from_id
                  WHERE l.status='proposed' ORDER BY l.confidence, l.id LIMIT 30""")
    st.caption(f"{len(links)} powiązań do przeglądu. Ogłoszenia: 100% = zgodny OCID i NIP zamawiającego, "
               "60% = zgodny jeden identyfikator. Projekty: zgodny NIP beneficjenta podnosi pewność, ale decyduje treść "
               "(sam NIP bez wspólnej treści nie wystarcza); bez identyfikatora najwyżej 80% (treść + miejscowość), "
               "sama treść najwyżej 45%. „Popraw” wskazuje innego kandydata dla projektu.")
    for _, lk in links.iterrows():
        c1, c2, c3, c4 = st.columns([6, 1, 1, 2])
        c1.markdown(f"**{lk.confidence:.0%}** · {lk.what}  \n_{lk.basis}_")
        alts = pd.DataFrame()
        if lk.from_kind == "project":
            alts = df("""SELECT l.id, pc.title FROM link l JOIN procedure pc ON pc.id=l.to_id
                         WHERE l.from_kind='project' AND l.from_id=? AND l.id<>? AND l.status<>'rejected'
                         ORDER BY l.confidence DESC""", (int(lk.from_id), int(lk.id)))
        try:
            if c2.button("Potwierdź", key=f"la{lk.id}"):
                review.decide(con, "link", int(lk.id), "approve", reviewer); st.rerun()
            if c3.button("Odrzuć", key=f"lr{lk.id}"):
                review.decide(con, "link", int(lk.id), "reject", reviewer); st.rerun()
            if not alts.empty:
                pick_alt = c4.selectbox("Popraw na", alts["id"], key=f"lalt{lk.id}", label_visibility="collapsed",
                                        format_func=lambda i, a=alts: "→ " + a.set_index("id").loc[i, "title"][:60])
                if c4.button("Popraw", key=f"lc{lk.id}"):
                    review.decide(con, "link", int(lk.id), "reject", reviewer, note=f"poprawione na powiązanie {int(pick_alt)}")
                    review.decide(con, "link", int(pick_alt), "approve", reviewer, note=f"poprawka powiązania {int(lk.id)}")
                    st.rerun()
        except ValueError as err:
            st.error(str(err))

    st.subheader("Katalog zdarzeń (edycja bez zmian w kodzie)")
    catalog = df("SELECT code, name, description, keywords, mitigations, status, origin FROM risk_category ORDER BY code")
    edited = st.data_editor(catalog, hide_index=True, width="stretch", disabled=["code", "origin"],
                            key="catalog")
    if st.button("Zapisz katalog"):
        try:
            for (_, old), (_, new) in zip(catalog.iterrows(), edited.iterrows()):
                diff = {c: new[c] for c in ("name", "description", "keywords", "mitigations", "status") if new[c] != old[c]}
                if diff:
                    review.decide(con, "risk_category", old["code"], "edit", reviewer, diff)
            risk.analyze_all(con)
            st.success("Zapisano. Zdarzenia oczekujące przeliczono według nowego katalogu.")
        except ValueError as err:
            st.error(str(err))
    st.subheader("Historia decyzji")
    st.dataframe(df("SELECT at, reviewer, entity, entity_id, action, old_json, new_json, note FROM review_log ORDER BY id DESC LIMIT 50"),
                 hide_index=True, width="stretch")

# --- Baza przypadków -------------------------------------------------------------------------
with tab_cases:
    all_rows = st.toggle("Pokaż też umowy spoza sektora (kod CPV sektora tylko jako poboczny)", value=False)
    cases = df("""SELECT c.id, p.title, p.buyer_name, c.contractor_name, c.value,
        (SELECT value_num FROM cost_time WHERE contract_id=c.id AND metric='value_paid') AS paid,
        (SELECT value_num FROM cost_time WHERE contract_id=c.id AND metric='cost_delta_pct') AS delta,
        (SELECT value_num FROM cost_time WHERE contract_id=c.id AND metric='on_time') AS on_time,
        (SELECT COUNT(*) FROM contract_change WHERE contract_id=c.id) AS changes,
        (SELECT COUNT(*) FROM risk_event WHERE contract_id=c.id AND status<>'rejected') AS events
        FROM contract c JOIN procedure p ON p.id=c.procedure_id
        WHERE ? OR in_sector(p.title, p.cpv) ORDER BY events DESC, c.id""", (int(all_rows),))
    st.caption(f"{len(cases)} umów")
    st.dataframe(cases.rename(columns={
        "title": "postępowanie", "buyer_name": "zamawiający", "contractor_name": "wykonawca", "value": "wartość [zł]",
        "paid": "wypłacono [zł]", "delta": "Δ koszt [%]", "on_time": "w terminie (1 = tak)", "changes": "zmiany",
        "events": "zdarzenia"}), hide_index=True, width="stretch")
    titles = dict(zip(cases["id"], cases["title"].fillna("")))
    pick = st.selectbox("Przebieg umowy", cases["id"], format_func=lambda i: titles.get(i, "")[:100])
    if pick is not None:
        st.markdown("**Łańcuch przypadku** " + KIND_LABEL["source"])
        head = con.execute("""SELECT p.id AS pid, p.ocid, p.bzp_number, p.title, p.buyer_name, p.buyer_nip, p.buyer_city, p.cpv,
                                     c.contractor_name, c.contractor_nip, c.signed_date, c.duration_text, c.value, c.eu_funded
                              FROM contract c JOIN procedure p ON p.id=c.procedure_id WHERE c.id=?""", (int(pick),)).fetchone()
        projs = df("""SELECT pr.title AS projekt, pr.cst_number AS numer, l.method AS metoda, l.confidence AS pewność,
                             l.basis AS podstawa, l.status FROM link l JOIN project pr ON pr.id=l.from_id
                      WHERE l.from_kind='project' AND l.to_kind='procedure' AND l.to_id=?""", (head["pid"],))
        ted = df("""SELECT n.number AS ogłoszenie_TED, n.published AS data, l.confidence AS pewność, l.basis AS podstawa, n.url
                    FROM link l JOIN notice n ON n.id=l.from_id
                    WHERE l.from_kind='notice' AND l.to_kind='procedure' AND l.to_id=?""", (head["pid"],))
        c1, c2, c3 = st.columns(3)
        c1.markdown("**Projekt**  \n" + ("  \n".join(f"{r.projekt} ({r.metoda}, pewność {r.pewność:.0%}, {r.status})"
                                                       for r in projs.itertuples()) if not projs.empty
                                         else "brak dopasowanego projektu z pliku"))
        c2.markdown(f"**Postępowanie**  \n{head['title'][:120]}  \nOCID: `{head['ocid']}` · ogłoszenie: `{head['bzp_number'] or 'brak'}`"
                    f"  \nzamawiający: {head['buyer_name']} (NIP {head['buyer_nip'] or 'brak'}, {head['buyer_city'] or ''})")
        c3.markdown(f"**Umowa**  \nwykonawca: {head['contractor_name'] or 'brak'} (NIP {head['contractor_nip'] or 'brak'})"
                    f"  \npodpisana: {head['signed_date'] or 'brak'} · czas: {head['duration_text'] or 'brak'}"
                    f"  \nwartość: {(head['value'] or 0):,.2f} zł · UE: {'tak' if head['eu_funded'] else 'nie'}".replace(",", " "))
        ch = df("""SELECT n.published AS data, n.number AS ogłoszenie, ch.legal_basis AS podstawa, ch.reason AS przyczyna,
                          ch.value AS kwota, ch.price_increase AS wzrost FROM contract_change ch JOIN notice n ON n.id=ch.notice_id
                   WHERE ch.contract_id=? ORDER BY n.published""", (int(pick),))
        if not ch.empty:
            ch["kwota"] = ch["kwota"].map(lambda v: "brak" if pd.isna(v) else f"{v:,.2f} zł".replace(",", " "))
            ch["wzrost"] = ch["wzrost"].map({1: "tak", 0: "nie"}).fillna("brak")
            st.markdown(f"**Zmiany umowy ({len(ch)})**")
            st.dataframe(ch, hide_index=True, width="stretch")
        if not ted.empty:
            st.markdown("**Powiązane ogłoszenia TED**")
            st.dataframe(ted, hide_index=True, width="stretch", column_config={"url": st.column_config.LinkColumn("link")})
        st.markdown("**Oś czasu** " + KIND_LABEL["source"])
        tl = df("""SELECT n.published AS data, n.notice_type AS typ, n.number AS ogłoszenie, n.url FROM notice n
                   JOIN source s ON s.id=n.source_id WHERE s.id IN (
                     SELECT source_id FROM contract WHERE id=? UNION SELECT source_id FROM contract_change WHERE contract_id=?
                     UNION SELECT source_id FROM cost_time WHERE contract_id=?) ORDER BY n.published""",
                (int(pick), int(pick), int(pick)))
        st.dataframe(tl, hide_index=True, width="stretch",
                     column_config={"url": st.column_config.LinkColumn("link")})
        st.markdown("**Koszty i terminy**")
        st.dataframe(df("SELECT metric, value_num, value_text, kind, basis FROM cost_time WHERE contract_id=?", (int(pick),)),
                     hide_index=True, width="stretch")
        st.markdown("**Zdarzenia ryzyka**")
        att = st.file_uploader("Dołącz dokument do tej umowy (PDF, DOCX): aneks, protokół, raport", type=["pdf", "docx", "txt"],
                               key=f"doc_{pick}")
        if att is not None and st.button("Wczytaj dokument i wyszukaj zdarzenia"):
            try:
                r = documents.register(con, att.name, att.getvalue(), contract_id=int(pick))
                st.success(f"{att.name}: {r['units']} stron/akapitów, {r['events_added']} zdarzeń do decyzji eksperta"
                           + (" (plik był już wgrany)" if r["duplicate"] else ""))
                if r["scanned_pages"]:
                    st.warning(f"Strony bez tekstu (skan): {', '.join(map(str, r['scanned_pages']))}")
            except Exception as exc:
                st.error(f"Nie udało się odczytać pliku: {exc}")
        st.dataframe(df("SELECT category_code, status, confidence, evidence_quote, evidence_ref FROM risk_event WHERE contract_id=?",
                        (int(pick),)), hide_index=True, width="stretch")

# --- Dowód na historii ------------------------------------------------------------------------
with tab_proof:
    st.markdown("Czy flaga ryzyka postawiona **w dniu podpisania umowy** trafia w to, co się potem stało? "
                "Dla każdej zakończonej umowy system zna tylko to, co było wiadome przy podpisaniu (wartość, planowany czas, "
                "finansowanie UE, zakres, zamawiający), a model uczy się wyłącznie na innych umowach. Wynik porównujemy z faktem z ogłoszenia o wykonaniu (pkt 5.3).")
    with st.expander("Jak czytać te liczby"):
        st.markdown(
            "- **Piątki umów:** wszystkie zakończone umowy szeregujemy od najniższej do najwyższej oceny i dzielimy na pięć "
            "równych grup. Jeśli ocena coś znaczy, w kolejnych grupach powinno być coraz więcej umów po terminie.\n"
            "- **Przewidziane a faktyczne:** szary słupek to średnia ocena w grupie, czerwony to odsetek umów, które naprawdę "
            "skończyły się po terminie (pkt 5.3 ogłoszenia o wykonaniu). Bliskie słupki oznaczają, że ocenie można ufać jako "
            "prawdopodobieństwu.\n"
            "- **Trafność rankingu (AUC):** szansa, że z dwóch losowych umów (jednej opóźnionej, jednej nie) wyżej ocenimy tę "
            "opóźnioną. 0,5 to rzut monetą, 1 to ideał; 0,65–0,7 przy samych danych z dnia podpisania to realny sygnał.\n"
            "- **Koszt w przedziale p10–p90:** w ilu przypadkach faktyczna zmiana kosztu zmieściła się w przedziale podanym z "
            "podobnych umów. Przedział z założenia ma obejmować ok. 80%.\n"
            "- **Bez przecieku:** oceniając umowę, model nie widział jej ani umów jej zamawiającego; w wariancie czasowym zna "
            "tylko wyniki opublikowane przed podpisaniem.")
    mode = st.radio("Wariant testu", ["loo", "time"], horizontal=True, format_func=lambda m: {
        "loo": "wszystkie inne umowy (bez tego samego zamawiającego)",
        "time": "tylko wyniki znane przed podpisaniem (jakby system działał wtedy)"}[m])
    if st.button("Uruchom test na historii"):
        with st.spinner("Oceniam każdą zakończoną umowę modelem, który jej nie widział (ok. minuty przy 3000 umów)…"):
            st.session_state["bt"] = backtest.run(con, mode)
    last = con.execute("SELECT metrics_json, cases_json, created_at FROM backtest_run WHERE mode=? ORDER BY id DESC LIMIT 1",
                       (mode,)).fetchone()
    bt = st.session_state.get("bt") if st.session_state.get("bt", {}).get("metrics", {}).get("mode") == mode else None
    if bt is None and last:
        bt = {"metrics": json.loads(last[0]), "cases": json.loads(last[1])}
    bt_error = bt and (bt.get("error") or bt.get("metrics", {}).get("error"))
    if bt_error:
        st.warning(bt_error)
    elif bt:
        m = bt["metrics"]
        cal_rows = m.get("calibration") or []
        if len(cal_rows) >= 2 and cal_rows[0]["actual_pct"]:
            lo, hi = cal_rows[0], cal_rows[-1]
            ratio = f"{hi['actual_pct'] / lo['actual_pct']:.1f}".replace(".", ",")
            st.success(f"Umowy z najwyższą oceną w dniu podpisania kończyły się po terminie **{ratio} razy "
                       f"częściej** niż umowy z najniższą: {hi['actual_pct']:.0f}% wobec {lo['actual_pct']:.0f}% "
                       f"(po {hi['n']} umów w grupie, ocena liczona bez danych o tej umowie i jej zamawiającym).")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Ocenione umowy", m["n"], help="zakończone umowy z faktem z pkt 5.3")
        c2.metric("Po terminie wśród flagowanych", f"{m['precision_pct']:.0f}%",
                  delta=f"{m['precision_pct'] - m['base_rate_pct']:+.0f} pp wobec średniej {m['base_rate_pct']:.0f}%")
        a2 = lambda v: f"{v:.2f}".replace(".", ",")  # noqa: E731
        c3.metric("Trafność rankingu (AUC)", a2(m["auc"]), help="0,5 = rzut monetą, 1 = idealnie")
        c4.metric("Koszt w przedziale p10–p90", f"{m['cost_band_coverage_pct']:.0f}%" if m["cost_band_coverage_pct"] else "—",
                  help=f"oczekiwane ok. 80%, n = {m['cost_band_n']}")
        ci = m.get("auc_ci90")
        st.caption(f"{KIND_LABEL['calc']} · flagowane: {m['flag_top']} ({m['flagged']}, z czego po terminie {m['flagged_late']}). "
                   f"Wykryte opóźnienia: {pl(m['recall_pct'])}% wszystkich. "
                   + (f"Punkty odniesienia: podobne umowy (treść + wartość) AUC {a2(m['auc_similar'])}, "
                      if m.get("auc_similar") is not None else "")
                   + (f"sama wartość umowy AUC {a2(m['auc_value_only'])}. " if m.get("auc_value_only") else "")
                   + (f"Przedział 90% dla AUC z bootstrapu: {a2(ci[0])}–{a2(ci[1])}. " if ci else "")
                   + ("Przedział obejmuje 0,5, więc sygnał jest jeszcze niepewny: potrzeba większej próby."
                      if ci and ci[0] <= 0.5 else ""))
        if m.get("calibration"):
            cal = pd.DataFrame(m["calibration"])
            cal["grupa"] = cal["group"].map(lambda g: f"{g} ({'najniższa ocena' if g == 1 else 'najwyższa ocena' if g == len(cal) else 'środek'})")
            long = cal.melt(id_vars=["grupa", "n"], value_vars=["predicted_pct", "actual_pct"], var_name="seria",
                            value_name="pct")
            long["seria"] = long["seria"].map({"predicted_pct": "przewidziane w dniu podpisania",
                                               "actual_pct": "faktycznie po terminie (pkt 5.3)"})
            import altair as alt
            chart = alt.Chart(long).mark_bar().encode(
                x=alt.X("grupa:N", title="piątki umów uszeregowanych według oceny ryzyka", sort=None,
                        axis=alt.Axis(labelAngle=0)),
                xOffset="seria:N",
                y=alt.Y("pct:Q", title="odsetek po terminie (%)"),
                color=alt.Color("seria:N", title=None, scale=alt.Scale(
                    domain=["przewidziane w dniu podpisania", "faktycznie po terminie (pkt 5.3)"],
                    range=["#9aa5b1", "#c0392b"]), legend=alt.Legend(orient="top", labelLimit=400)),
                tooltip=["grupa", "seria", alt.Tooltip("pct:Q", title="% po terminie"), "n"]).properties(height=320)
            n_lo, n_hi = int(cal["n"].min()), int(cal["n"].max())
            st.markdown("**Czy wysoka ocena znaczy więcej opóźnień?** Każda piąta umów ma n = "
                        + (f"{n_lo}." if n_lo == n_hi else f"{n_lo}–{n_hi}."))
            st.altair_chart(chart, width="stretch")
        show = backtest.showcase(con, bt["cases"], limit=3)
        if show:
            st.markdown("**Przypadki pokazowe:** flaga w dniu podpisania → co się potem stało " + KIND_LABEL["source"])
            for c in show:
                with st.expander(f"⚑ ryzyko {c['p_late']:.0%} · {c['title'][:90]} · {c['value']:,.0f} zł".replace(",", " ")):
                    st.markdown(f"**Dzień podpisania ({c['signed_date']}, plan: {c['duration_text'] or 'brak'}):** "
                                f"ocena {c['p_late']:.0%}" + (f", bo: {', '.join(c['why'])}" if c.get("why") else "") + ".")
                    st.markdown("**Co się stało (cytaty z ogłoszeń):**")
                    for e in c["events"]:
                        st.markdown(f"- `{e['category_code']}` „{(e['evidence_quote'] or '')[:300]}” ({e['evidence_ref']})")
                    st.dataframe(pd.DataFrame(c["timeline"]).rename(columns={
                        "published": "data", "notice_type": "ogłoszenie", "number": "numer"}),
                        hide_index=True, width="stretch",
                        column_config={"url": st.column_config.LinkColumn("link")})
        if m.get("weights"):
            st.markdown("**Co podnosi ryzyko opóźnienia** (waga cechy w modelu; dodatnia = częściej po terminie)")
            st.dataframe(pd.DataFrame(m["weights"])[["label", "weight"]].rename(
                columns={"label": "cecha znana w dniu podpisania", "weight": "waga"}).sort_values("waga", ascending=False),
                hide_index=True, width="stretch")
        bt_cases = pd.DataFrame(bt["cases"]).sort_values("p_late", ascending=False)
        if "why" in bt_cases:
            bt_cases["dlaczego"] = bt_cases["why"].map(lambda w: ", ".join(w) if isinstance(w, list) else "")
        else:
            bt_cases["dlaczego"] = ""
        bt_cases["fakt"] = bt_cases["late"].map({1: "po terminie", 0: "w terminie"})
        st.dataframe(bt_cases[["number", "title", "value", "p_late", "dlaczego", "fakt", "cost_delta", "cost_inside"]].rename(columns={
            "number": "ogłoszenie o wykonaniu", "title": "postępowanie", "value": "wartość umowy",
            "p_late": "ryzyko w dniu podpisania", "cost_delta": "Δ koszt %", "cost_inside": "koszt w przedziale"}),
            hide_index=True, width="stretch")

# --- Monitorowanie umów w toku ----------------------------------------------------------------
with tab_mon:
    st.markdown("Umowy **w toku** (bez ogłoszenia o wykonaniu): każde nowe ogłoszenie o zmianie daje alert z oceną "
                "istotności i źródłem. " + KIND_LABEL["calc"])
    c1, c2 = st.columns(2)
    if c1.button("Sprawdź nowe ogłoszenia BZP (ostatnie 7 dni)"):
        with st.spinner("Pobieram ogłoszenia i oceniam zmiany…"):
            sector = ingest.load_sector(CONFIG_DIR / "sectors" / f"{SECTOR}.json")
            st.json(monitor.run(con, sector, resolve(cfg["data"]["cache_dir"]), 7, True))
    if c2.button("Oceń zmiany już zapisane w bazie"):
        st.json(monitor.run(con, None, resolve(cfg["data"]["cache_dir"]), 7, False))
    alerts = df("""SELECT a.id, a.severity AS istotność, p.title AS umowa, a.summary AS "co się zmieniło",
                   a.evidence_ref AS źródło, a.status FROM monitor_alert a JOIN contract c ON c.id=a.contract_id
                   JOIN procedure p ON p.id=c.procedure_id WHERE in_sector(p.title, p.cpv)
                   ORDER BY CASE a.severity WHEN 'wysoka' THEN 0 WHEN 'średnia' THEN 1 ELSE 2 END, a.id DESC""")
    if alerts.empty:
        st.caption("Brak alertów. Uruchom sprawdzenie.")
    else:
        st.caption(f"{len(alerts)} alertów, nowe: {int((alerts['status'] == 'new').sum())}")
        st.dataframe(alerts.drop(columns=["id"]), hide_index=True, width="stretch")
        if st.button("Oznacz wszystkie jako przejrzane"):
            con.execute("UPDATE monitor_alert SET status='seen' WHERE status='new'"); con.commit(); st.rerun()

# --- Zasilanie -------------------------------------------------------------------------------
with tab_feed:
    c1, c2 = st.columns(2)
    d_from = c1.date_input("Od", dt.date.fromisoformat(cfg["ingest"]["date_from"]))
    d_to = c2.date_input("Do", dt.date.fromisoformat(cfg["ingest"]["date_to"]))
    if st.button("Pobierz z BZP i przeanalizuj"):
        with st.spinner("Pobieram ogłoszenia o zmianie i wykonaniu umów…"):
            sector = ingest.load_sector(CONFIG_DIR / "sectors" / f"{SECTOR}.json")
            stats = ingest.run(con, sector, d_from, d_to, resolve(cfg["data"]["cache_dir"]))
            risk.analyze_all(con)
        st.json(stats)
    if st.button("Pobierz z TED (drugie źródło) i połącz"):
        with st.spinner("Pobieram ogłoszenia TED sektora…"):
            sector = ingest.load_sector(CONFIG_DIR / "sectors" / f"{SECTOR}.json")
            st.json(ted_ingest.run(con, sector, d_from, d_to, resolve(cfg["data"]["cache_dir"])))
    st.subheader("Rekordy projektów (.xls, .xlsx, .csv)")
    st.caption("Plik z wykazem projektów: system sam dopasuje je do postępowań BZP i wykaże błędy w danych.")
    up = st.file_uploader("Wczytaj plik projektów", type=["xls", "xlsx", "csv"])
    if up is not None and st.button("Wczytaj i dopasuj"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / up.name
            path.write_bytes(up.getvalue())
            try:
                res = projects.import_file(con, path, SECTOR)
                res["matching"] = projects.match_all(con)
            except ValueError as err:
                st.error(str(err)); res = None
        if res:
            st.success(f"Wczytano {res['imported']} projektów, propozycji powiązań: {res['matching']['links']}, "
                       f"bez pewnego powiązania (do eksperta): {', '.join(res['matching']['unmatched']) or 'brak'}")
            if res["issues"]:
                st.warning("Problemy w danych wejściowych (wykryte automatycznie)")
                st.dataframe(pd.DataFrame(res["issues"]), hide_index=True, width="stretch")
    st.subheader("Raport łączeń")
    st.json(enrich.link_report(con))
    if st.button("Eksportuj wszystkie rekordy (CSV i JSON)"):
        st.json(export.export_all(con, resolve("data/export")))
    st.subheader("Log zapytań i operacji")
    st.dataframe(df("SELECT at, source, op, detail_json FROM ops_log ORDER BY id DESC LIMIT 100"),
                 hide_index=True, width="stretch")
