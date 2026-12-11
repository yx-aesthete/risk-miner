"""Raport z analizy nowej inwestycji do akt: samodzielny plik HTML (drukowalny do PDF z przeglądarki).

Każda pozycja ma oznaczenie rodzaju (dane źródłowe / obliczenie / wniosek modelu), liczebność próby i źródło.
"""
from __future__ import annotations

import datetime as dt
from html import escape

KIND = {"source": ("dane źródłowe", "#2f6fdd"), "calc": ("obliczenie", "#2e9e4f"), "model": ("wniosek modelu", "#e08a1e")}


def _k(kind: str) -> str:
    label, color = KIND.get(kind, KIND["calc"])
    return f'<span class="k" style="border-color:{color};color:{color}">{label}</span>'


def _pct(v) -> str:
    return "brak danych" if v is None else f"{v:.1f}%".replace(".", ",")


def _zl(v) -> str:
    return "brak" if not v else f"{v:,.0f} zł".replace(",", " ")


def _section(title: str, body: str) -> str:
    return f"<h2>{escape(title)}</h2>{body}" if body else ""


def build(text: str, res: dict, generated: dt.datetime | None = None) -> str:
    generated = generated or dt.datetime.now()
    f = res.get("features", {}).get("values", {})
    fc = res.get("forecast", {})
    plan = res.get("plan") or {}
    rk, sc, co = plan.get("risk") or {}, plan.get("schedule") or {}, plan.get("cost") or {}
    parts = [f"<p class='muted'>Analiza nr {res.get('analysis_id', '—')} · wygenerowano {generated:%Y-%m-%d %H:%M} · "
             "Risk Miner, dane: ogłoszenia BZP i TED</p>",
             f"<h2>Opis inwestycji {_k('source')}</h2><blockquote>{escape(text or '(z dokumentu)')}</blockquote>",
             f"<p>Odczytane cechy {_k('calc')}: wartość {_zl(f.get('value_pln'))}, czas {f.get('duration_months') or 'brak'} mies., "
             f"długość sieci {f.get('network_km') or 'brak'} km.</p>"]
    doc = res.get("document") or {}
    if doc.get("issues"):
        rows = "".join(f"<tr><td>{escape(i['category'])}</td><td>{escape(i['ref'])}</td><td>{escape(i['quote'][:300])}</td></tr>"
                       for i in doc["issues"])
        parts.append(_section("Zagadnienia z dokumentu",
                              f"<p>{_k('source')}</p><table><tr><th>kategoria</th><th>miejsce</th><th>fragment</th></tr>{rows}</table>"))
    if rk:
        drivers = ", ".join(d["label"] for d in rk.get("drivers", []) if d["effect"] > 0) or "—"
        parts.append(_section("Ryzyko opóźnienia",
                              f"<p>{_k('calc')} <b>{_pct(rk['p_late_pct'])}</b> wobec średniej {_pct(rk['base_rate_pct'])} "
                              f"(n = {rk['n']} zakończonych umów). Najbardziej podnosi: {escape(drivers)}. "
                              f"Metoda: {escape(rk['basis'])}.</p>"))
    if sc.get("months_p50") is not None:
        body = (f"<p>{_k('calc')} Typowy czas dla umów o wartości {_zl(sc['value_band'][0])}–{_zl(sc['value_band'][1])}: "
                f"mediana {sc['months_p50']} mies. (p25–p75: {sc['months_p25']}–{sc['months_p75']}, n = {sc['n']}).")
        if sc.get("suggested_months"):
            body += f" Czas zalecany: <b>{sc['suggested_months']:.0f} mies.</b>"
        if sc.get("plan_months"):
            sh, lo = sc["late_shorter"], sc["late_longer"]
            body += (f"</p><p>Plan {sc['plan_months']} mies.: <b>{escape(sc['verdict'])}</b>. Umowy z czasem nie dłuższym: "
                     f"po terminie {_pct(sh['pct'])} ({sh['late']} z {sh['n']}); z dłuższym: {_pct(lo['pct'])} ({lo['late']} z {lo['n']}).")
        ex = sc.get("extensions") or {}
        if ex.get("p50") is not None:
            body += f"</p><p>Przedłużenia terminu w tej grupie: mediana {ex['p50']} dni, p90 {ex['p90']} dni (n = {ex['n']})."
        parts.append(_section("Harmonogram", body + "</p>"))
    cq = fc.get("cost_delta_pct") or {}
    ds = fc.get("delay_share") or {}
    body = f"<p>{_k('calc')} W grupie porównawczej po terminie: {_pct(ds.get('pct'))} ({ds.get('late')} z {ds.get('n')}). "
    if cq.get("p50") is not None:
        body += f"Odchylenie kosztu: mediana {_pct(cq['p50'])}, p10–p90 {_pct(cq['p10'])} … {_pct(cq['p90'])} (n = {cq['n']}). "
    if co.get("recommendation"):
        body += escape(co["recommendation"]) + "."
    parts.append(_section("Kosztorys i grupa porównawcza", body + f" Niepewność: {escape(fc.get('uncertainty', ''))}.</p>"))
    if res.get("flags"):
        items = "".join(f"<li><b>{escape(fl['name'])}</b>: {fl['cases']} z {fl['n']} podobnych umów. "
                        f"Rekomendacja {_k('source')}: {escape(fl['recommendation']['text'])} "
                        f"<span class='muted'>Przypadki: {escape('; '.join(fl['evidence'][:3]))}</span></li>"
                        for fl in res["flags"])
        parts.append(_section("Czerwone flagi", f"<ul>{items}</ul>"))
    if res.get("clauses"):
        items = "".join(f"<li>{escape(c['text'])} {_k(c['kind'])}<br><span class='muted'>podstawa: {escape(c['basis'])}</span></li>"
                        for c in res["clauses"])
        parts.append(_section("Propozycje zapisów umownych", f"<ul>{items}</ul>"))
    if res.get("similar"):
        rows = "".join(f"<tr><td>{s['score']:.2f}</td><td>{escape(s['title'][:110])}</td><td>{escape(s.get('buyer_name') or '')}</td>"
                       f"<td>{_zl(s['value'])}</td><td>{'tak' if s['on_time'] == 0 else 'nie' if s['on_time'] == 1 else 'brak'}</td>"
                       f"<td>{escape(s.get('ref') or '')}</td></tr>" for s in res["similar"][:15])
        parts.append(_section("Podobne zakończone umowy",
                              f"<p>{_k('calc')}</p><table><tr><th>podob.</th><th>umowa</th><th>zamawiający</th><th>wartość</th>"
                              f"<th>po terminie</th><th>źródło</th></tr>{rows}</table>"))
    parts.append("<p class='muted'>Oceny są wynikiem obliczeń na danych historycznych i wymagają oceny eksperta. "
                 "Wszystkie źródła to publiczne ogłoszenia; numer ogłoszenia prowadzi do treści w BZP.</p>")
    return f"""<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Risk Miner: analiza inwestycji</title>
<style>body{{font:15px/1.5 -apple-system,Helvetica,Arial,sans-serif;color:#1c2430;max-width:960px;margin:32px auto;padding:0 20px}}
h1{{font-size:26px}}h2{{font-size:19px;margin-top:26px;border-bottom:1px solid #e3e7ec;padding-bottom:4px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}td,th{{border-bottom:1px solid #e3e7ec;padding:5px;text-align:left;vertical-align:top}}
.k{{display:inline-block;font-size:11px;border:1px solid;border-radius:4px;padding:0 5px;margin-left:4px}}
.muted{{color:#5b6675;font-size:13px}}blockquote{{margin:0;padding:8px 12px;background:#f5f7f9;border-radius:6px}}</style></head>
<body><h1>Analiza planowanej inwestycji</h1>{''.join(parts)}</body></html>"""
