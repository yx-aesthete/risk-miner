# Risk Miner: pamięć instytucjonalna inwestycji wod-kan (HackNation 2026 · zadanie 02 MFiPR)

**Problem:** wiedza o tym, co naprawdę działo się w zrealizowanych inwestycjach (aneksy, opóźnienia, przekroczenia), jest rozproszona po tysiącach ogłoszeń i nikt jej nie wykorzystuje przy planowaniu kolejnych.
**Rozwiązanie:** Risk Miner sam pobiera z BZP i TED ogłoszenia o zmianach i wykonaniu umów, buduje z nich bazę przypadków z faktycznym odchyleniem kosztu i czasu, wykrywa zdarzenia ryzyka z cytatem ze źródła i daje ekspertowi je zatwierdzić. Dla nowej inwestycji, z opisu albo z PDF/DOCX, wskazuje podobne zakończone umowy, ryzyko opóźnienia z wyjaśnieniem, ocenę harmonogramu i kosztorysu, czerwone flagi i propozycje zapisów umownych, każdą z podstawą.
**Rozwiązanie w liczbach** (ogłoszenia BZP z I 2024–VI 2025, wszystko liczone automatycznie):
- **2724 inwestycji wod-kan** w bazie (z 6081 umów z kodem CPV sektora; drogi z kanalizacją deszczową, szkoły i usługi utrzymania odsiane), **2176 zdarzeń ryzyka** z cytatem i numerem ogłoszenia; trafność wstępnie oceniona na próbie, bez walidacji eksperckiej (`docs/OCENA-ZDARZEN.md`).
- **7300 powiązań między ogłoszeniami** (zamówienie, wynik, zmiana, wykonanie) dociągniętych po numerach z treści i zweryfikowanych automatycznie: zgodny OCID i NIP zamawiającego; 5 niepewnych czeka na eksperta, 0 błędnych.
- **Dowód na historii, 2607 zakończonych umów:** ocena z cech znanych w dniu podpisania kontra fakt z ogłoszenia o wykonaniu. Umowy z najwyższą piątą oceny kończyły się po terminie **3,1 razy częściej** niż te z najniższą (47% wobec 15%, po 521 umów w grupie). Przewidywania zgadzają się z faktem w każdej piątce (16/24/32/39/50% przewidziane, 15/24/32/42/47% faktycznie).
- **Bez przecieku:** model oceniający umowę nie widział ani jej, ani umów jej zamawiającego. AUC 0,65 (90%: 0,64–0,67).
- **Jakby system działał wtedy:** w wariancie ściśle czasowym model zna tylko wyniki opublikowane przed podpisaniem. Na 1084 umowach AUC 0,65 (90%: 0,61–0,68); z flagowanej ćwiartki 31% skończyło po terminie, wobec 20% średnio.
- **Koszt:** przedział p10–p90 z podobnych umów trafia w 79% przypadków przy oczekiwanych 80%.

## Jak uruchomić
Strona projektu: https://riskminer.madejski.it. Lokalnie:
```bash
uv run python -m riskminer demo && uv run streamlit run app.py
```
`demo` wczytuje migawkę bazy zbudowaną tym samym potokiem z ogłoszeń BZP z I 2024–VI 2025 (8 MB, bez czekania na pobieranie). Pobieranie na żywo, np. do testu integracji: `uv run python -m riskminer ingest --from 2025-07-01 --to 2025-07-07 && uv run python -m riskminer analyze`. Ponowne uruchomienie dokłada tylko nowe ogłoszenia.
Wymaga `uv` (https://docs.astral.sh/uv/). Bez `uv` (Python 3.11+): `python -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python -m riskminer demo && .venv/bin/streamlit run app.py`. Bez klucza i bez modelu językowego wszystko działa na regułach. Opcjonalnie lokalny model (np. Ollama z `qwen2.5:7b`) proponuje kategorie dla zmian, których reguły nie przypisały: `python -m riskminer model-classify --name qwen2.5:7b`. Każdy taki wniosek ma cytat sprawdzany w źródle i czeka na eksperta. Model ustawia się w `config/config.toml` (wzór: `config/config.example.toml`).

Inne polecenia: `python -m riskminer projects plik.xls` (rekordy projektów → dopasowanie do postępowań), `python -m riskminer ted` (drugie źródło: TED), `python -m riskminer enrich` (dociągnięcie ogłoszeń wskazanych w treści), `python -m riskminer links` (raport łączeń), `python -m riskminer new "opis inwestycji"` (analiza do JSON), `python -m riskminer export` (wszystkie rekordy do `data/export/*.csv|json`), `python -m riskminer backtest [--mode time]` (dowód na historii), `python -m riskminer monitor [--days 7]` (umowy w toku), `python -m riskminer model-classify` (opcjonalny model lokalny), `python -m riskminer demo [--force]` (migawka bazy). Testy: `uv run pytest -q`.

## Jak to działa
1. **Zasilanie:** publiczne API e-Zamówień (BZP), ogłoszenia o zmianie umowy i o wykonaniu umowy, filtrowane po CPV sektora z `config/sectors/wodkan.json`. Pamięć podręczna i log każdego zapytania, więc ponowne uruchomienie nie dubluje danych.
1a. **Drugie źródło:** TED (API v3) po CPV sektora: ogłoszenia o zamówieniu, udzieleniu i modyfikacji umów powyżej progów UE. Ogłoszenie TED łączy się z postępowaniem po NIP zamawiającego i treści tytułu, z pewnością i podstawą.
1b. **Rekordy projektów:** plik .xls/.xlsx/.csv (np. pakiet MFiPR). Kolumny rozpoznawane po nagłówkach. System sam wykazuje błędy (suma kontrolna NIP, braki, powtórzone numery, nieczytelne kwoty) i dopasowuje projekt do postępowań: najpierw NIP beneficjenta, potem treść tytułu ważona rzadkością słów i miejscowość; bez identyfikatora pewność najwyżej 80%.
1c. **Dokumenty PDF i DOCX:** PDF z warstwą tekstową strona po stronie (strony bez tekstu zgłaszane jako skan do OCR), DOCX akapit po akapicie z tabelami. Dokument dołączony do umowy (zakładka „Baza przypadków”) daje zdarzenia z cytatem i odwołaniem „plik, str. N”, które czekają na decyzję eksperta. Dokumenty wstępne nowej inwestycji uzupełniają jej opis i dają listę zagadnień ze stronami. Ten sam plik wgrany drugi raz nie dubluje danych (SHA-256).
2. **Łączenie:** po identyfikatorach z ogłoszeń: OCID, numer ogłoszenia BZP (wynik postępowania), NIP wykonawcy, data umowy. Zmiana i wykonanie tej samej umowy trafiają do jednego rekordu.
3. **Koszty i terminy:** wartość umowy (pkt 4.4), kwota wypłacona (5.5), termin dotrzymany czy nie (5.3), liczba zmian (5.4.1). Odchylenie liczone wzorem jest oznaczone jako obliczenie.
4. **Zdarzenia ryzyka:** przyczyny zmian (5.3, 5.4) przypisane do kategorii katalogu z cytowanym zdaniem i numerem punktu. Skutki: kwota zmiany i przedłużenie terminu w dniach, wyliczone z tekstu z podaną metodą. Wartości nieprawdopodobne są oznaczane jako podejrzany błąd danych i wyłączane z prognoz.
5. **Ekspert:** każde zdarzenie i powiązanie czeka na zatwierdzenie, poprawkę albo odrzucenie. Zdarzenie można oznaczyć jako wzorcowe: podobne zdania w kolejnych analizach dostają jego kategorię, z numerem wzorca jako podstawą. Katalog edytuje się w interfejsie, a historia decyzji jest zapisywana. Ponowna analiza nie nadpisuje decyzji eksperta.
6. **Ocena z dnia podpisania:** przejrzysta regresja logistyczna na tym, co wiadomo przy podpisaniu: wartość, tempo wydatków (zł na miesiąc planowanego czasu), środki UE, „zaprojektuj i wybuduj”, typ zamawiającego, zakres CPV. Każda ocena ma rozkład na cechy („dlaczego”).
7. **Dowód na historii** (zakładka i `python -m riskminer backtest [--mode time]`): każda zakończona umowa jest oceniana na cechach znanych w dniu jej podpisania, a ocenę porównuje się z faktem z pkt 5.3. Dwa warianty: model uczony bez tej umowy i bez umów jej zamawiającego oraz wariant ściśle czasowy, w którym model zna tylko wyniki opublikowane przed podpisaniem. Punkty odniesienia: podobne umowy (AUC 0,59) i sama wartość (0,60). Gdy wyników jest za mało do wiarygodnej miary, system pokazuje „za mało przypadków” zamiast liczby.
8. **Monitorowanie umów w toku** (zakładka i `python -m riskminer monitor [--days 7]`): pobiera ostatnie ogłoszenia, a dla każdej nowej zmiany umowy, która nie ma jeszcze ogłoszenia o wykonaniu, wystawia alert. Istotność: wysoka przy wzroście wynagrodzenia od 5% albo zdarzeniu terminu lub kosztu. Każdy alert ma kwotę, kategorie i numer ogłoszenia. Na danych z 18 miesięcy system wystawia 161 alertów, w tym 107 o wysokiej istotności.
9. **Nowa inwestycja:** cechy z opisu, podobieństwo treści i wartości z wyjaśnieniem, kwantyle Δ kosztu i odsetek opóźnień z n, flagi z przypadkami i rekomendacjami. Ocena harmonogramu: planowany czas wobec umów o podobnej wartości, odsetek opóźnień dla krótszych i dłuższych planów, czas zalecany i typowe przedłużenie terminu (mediana, p90). Ocena kosztorysu: rezerwa na zmiany z p75 i p90 Δ kosztu w grupie. Wynik jest zapisywany jako rekord, eksportowany do JSON i do raportu HTML do akt (drukowalnego do PDF), w którym każda pozycja ma oznaczenie rodzaju i źródło.

## Nowy sektor bez zmian w kodzie
Sektor to dwa pliki: `config/sectors/<kod>.json` (kody CPV, słowa w tytule, wykluczenia, cechy) i `config/catalog/<kod>_start.json` (katalog zdarzeń z działaniami i zapisami umownymi). Przykład: sektor drogowy (`drogi`, 3 kategorie własne: kolizje z sieciami, ZRID i wykup, organizacja ruchu).
```bash
RISKMINER_SECTOR=drogi uv run python -m riskminer ingest --from 2025-03-03 --to 2025-03-05   # 117 umów drogowych
RISKMINER_SECTOR=drogi uv run streamlit run app.py
```
Każdy sektor ma osobną bazę (`data/riskminer-<kod>.sqlite`), więc katalogi i decyzje ekspertów się nie mieszają.

## Zgodność z kryteriami zadania
Opis rozwiązania: `docs/OPIS.md`. Prezentacja: `docs/prezentacja/risk-miner.pdf`. Scenariusz demo: `docs/DEMO.md`. Mapa kryteriów: `docs/KRYTERIA-MAPA.md`. Architektura i model danych: `docs/ARCHITEKTURA.md`.

## Źródła i cytowania
Patrz `ZRODLA-I-CYTOWANIA.md`.
