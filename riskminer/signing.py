"""Model ryzyka opóźnienia z cech znanych w dniu podpisania umowy.

Przejrzysta regresja logistyczna (kilka cech, każda z nazwą po polsku), bez czarnej skrzynki:
każda ocena ma rozkład na udziały cech, więc ekspert widzi, dlaczego umowa dostała flagę.
Cechy pochodzą wyłącznie z ogłoszenia o zamówieniu i z umowy (wartość, planowany czas, CPV,
zamawiający, finansowanie UE), nigdy z ogłoszenia o wykonaniu.
Uczenie zawsze bez umów tego samego zamawiającego (podział na grupy po NIP), żeby wynik nie
przeciekał przez zamawiającego.
"""
from __future__ import annotations

import datetime as dt
import math
import re
import zlib

import numpy as np

FOLDS = 10
TIME_WINDOW = 25  # umów w oknie wariantu czasowego
MIN_TRAIN = 60   # znanych wyników, poniżej których umowa w wariancie czasowym nie jest oceniana
L2 = 1.0
ITER = 50

FEATURES = [
    ("log_value", "wartość umowy"),
    ("log_rate", "tempo wydatków (zł na miesiąc planowanego czasu)"),
    ("eu", "finansowanie ze środków UE"),
    ("design_build", "„zaprojektuj i wybuduj” (projekt w zakresie umowy)"),
    ("plant", "oczyszczalnia lub stacja uzdatniania"),
    ("company", "zamawiający jest spółką lub zakładem (nie gminą)"),
    ("n_cpv", "liczba kodów CPV (złożoność zakresu)"),
]
LABELS = dict(FEATURES)
# opis kierunkowy do wyjaśnień: (gdy cecha powyżej średniej / tak, gdy poniżej / nie)
DIRECTED = {
    "log_value": ("wysoka wartość umowy", "niska wartość umowy"),
    "log_rate": ("szybkie tempo wydatków (krótki czas na tę wartość)", "wolne tempo wydatków (dużo czasu na tę wartość)"),
    "eu": ("finansowanie UE", "bez finansowania UE"),
    "design_build": ("„zaprojektuj i wybuduj”", "sama budowa, bez projektowania"),
    "plant": ("oczyszczalnia lub stacja uzdatniania", "sieć, nie obiekt technologiczny"),
    "company": ("zamawiający: spółka lub zakład", "zamawiający: gmina"),
    "n_cpv": ("dużo kodów CPV (szeroki zakres)", "mało kodów CPV (wąski zakres)"),
}
NAMES = [k for k, _ in FEATURES]

_DESIGN = re.compile(r"zaprojekt|projektowan|dokumentacj|formule? .?zaprojektuj", re.I)
_PLANT = re.compile(r"oczyszczal|stacji uzdatn|stacja uzdatn|\bsuw\b", re.I)
_COMPANY = re.compile(r"sp\.|spółk|przedsiębiorstw|wodociąg|zakład", re.I)


def planned_months(duration_text: str | None, signed_date: str | None) -> float | None:
    """„24 miesiące”, „215 dni”, „do 2024-12-31” → miesiące planowanego czasu realizacji."""
    t = (duration_text or "").strip().lower()
    m = re.match(r"(\d+(?:[.,]\d+)?)\s*(mies|dni|dzie|tyg|lat|rok)", t)
    if m:
        n = float(m.group(1).replace(",", "."))
        unit = m.group(2)
        return {"mies": n, "dni": n / 30.4, "dzie": n / 30.4, "tyg": n / 4.35}.get(unit, n * 12)
    dates = re.findall(r"(\d{4}-\d{2}-\d{2})", t)
    if dates and (signed_date or len(dates) > 1):
        start = dates[0] if len(dates) > 1 else signed_date[:10]  # „od X do Y”: czas od X; „do Y”: od podpisania
        try:
            days = (dt.date.fromisoformat(dates[-1]) - dt.date.fromisoformat(start)).days
        except ValueError:
            return None
        return days / 30.4 if days > 0 else None
    return None


def features(case: dict) -> dict:
    """Surowe cechy jednej umowy (None = brak danych)."""
    value = case.get("value")
    months = case.get("months")
    if months is None:
        months = planned_months(case.get("duration_text"), case.get("signed_date"))
    text = f"{case.get('title') or ''} {case.get('cpv') or ''}"
    return {
        "log_value": math.log10(value) if value and value > 0 else None,
        "log_rate": math.log10(value / months) if value and months and value > 0 else None,
        "eu": None if case.get("eu_funded") is None else float(case["eu_funded"]),
        "design_build": float(bool(_DESIGN.search(case.get("title") or "") or "71320000" in (case.get("cpv") or ""))),
        "plant": float(bool(_PLANT.search(text))),
        "company": None if case.get("buyer_name") is None else float(bool(_COMPANY.search(case["buyer_name"]))),
        "n_cpv": math.log1p((case.get("cpv") or "").count("-")) if case.get("cpv") is not None else None,
    }


class Model:
    """Regresja logistyczna z L2, cechy standaryzowane, braki uzupełniane średnią ze zbioru uczącego."""

    def __init__(self, coef: np.ndarray, bias: float, mean: np.ndarray, sd: np.ndarray):
        self.coef, self.bias, self.mean, self.sd = coef, bias, mean, sd

    def _x(self, feats: dict) -> np.ndarray:
        raw = np.array([np.nan if feats[k] is None else feats[k] for k in NAMES], dtype=float)
        raw = np.where(np.isnan(raw), self.mean, raw)
        return (raw - self.mean) / self.sd

    def predict(self, feats: dict) -> float:
        z = float(self._x(feats) @ self.coef + self.bias)
        return 1 / (1 + math.exp(-z))

    def explain(self, feats: dict) -> list[dict]:
        """Udział każdej cechy w ocenie (w logitach), od największego w górę ryzyka."""
        x = self._x(feats)
        contrib = x * self.coef
        out = [{"feature": k, "label": DIRECTED[k][0 if z > 0 else 1], "value": feats[k], "effect": round(float(c), 3)}
               for k, z, c in zip(NAMES, x, contrib)]
        return sorted(out, key=lambda r: -r["effect"])

    def weights(self) -> list[dict]:
        return [{"feature": k, "label": LABELS[k], "weight": round(float(c), 3)} for k, c in zip(NAMES, self.coef)]


def fit(rows: list[dict], labels: list[int]) -> Model:
    X = np.array([[np.nan if r[k] is None else r[k] for k in NAMES] for r in rows], dtype=float)
    known = ~np.isnan(X)
    counts = known.sum(axis=0)
    mean = np.where(counts > 0, np.where(known, X, 0.0).sum(axis=0) / np.maximum(counts, 1), 0.0)
    X = np.where(np.isnan(X), mean, X)
    sd = X.std(axis=0)
    sd = np.where(sd < 1e-9, 1.0, sd)
    Z = (X - mean) / sd
    y = np.array(labels, dtype=float)
    Zb = np.hstack([Z, np.ones((len(Z), 1))])
    w = np.zeros(Zb.shape[1])
    reg = np.full(Zb.shape[1], L2)
    reg[-1] = 0.0  # bez kary na wyraz wolny
    for _ in range(ITER):  # Newton–Raphson
        p = 1 / (1 + np.exp(-(Zb @ w)))
        grad = Zb.T @ (p - y) + reg * w
        hess = (Zb * (p * (1 - p))[:, None]).T @ Zb + np.diag(reg)
        step = np.linalg.solve(hess, grad)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return Model(w[:-1], float(w[-1]), mean, sd)


def _fold(buyer_nip: str | None, case_id: int) -> int:
    key = (buyer_nip or f"brak-{case_id}").encode()
    return zlib.crc32(key) % FOLDS


def out_of_fold(cases: list[dict], mode: str = "loo") -> dict[int, dict]:
    """Ocena każdej umowy modelem, który jej nie widział.

    loo: 10 grup po NIP zamawiającego (umowy tego samego zamawiającego nigdy w uczeniu),
    time: uczenie tylko na umowach, których wynik opublikowano wcześniej (okno rosnące, 10 kroków).
    """
    feats = {c["id"]: features(c) for c in cases}
    late = {c["id"]: 1 - int(c["on_time"]) for c in cases}
    preds: dict[int, dict] = {}
    if mode == "time":
        order = sorted(cases, key=lambda c: c.get("outcome_published") or "")
        step = max(1, len(order) // FOLDS)
        for start in range(2 * step, len(order), step):
            train, test = order[:start], order[start:start + step]
            if len({late[c["id"]] for c in train}) < 2:
                continue
            m = fit([feats[c["id"]] for c in train], [late[c["id"]] for c in train])
            preds.update({c["id"]: _score(m, feats[c["id"]]) for c in test})
        return preds
    for f in range(FOLDS):
        train = [c for c in cases if _fold(c.get("buyer_nip"), c["id"]) != f]
        test = [c for c in cases if _fold(c.get("buyer_nip"), c["id"]) == f]
        if not test or len({late[c["id"]] for c in train}) < 2:
            continue
        m = fit([feats[c["id"]] for c in train], [late[c["id"]] for c in train])
        preds.update({c["id"]: _score(m, feats[c["id"]]) for c in test})
    return preds


def _score(m: Model, feats: dict) -> dict:
    top = [e for e in m.explain(feats) if e["effect"] > 0.05][:2]
    return {"p": m.predict(feats), "why": [e["label"] for e in top]}


def fit_all(cases: list[dict]) -> Model:
    return fit([features(c) for c in cases], [1 - int(c["on_time"]) for c in cases])
