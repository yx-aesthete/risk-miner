# Risk Miner: opis rozwiązania

## Problem
Każda inwestycja publiczna zostawia w Biuletynie Zamówień Publicznych pełny ślad: ogłoszenie o zamówieniu, wynik, zmiany umowy z przyczynami (art. 455 Pzp) i ogłoszenie o wykonaniu z kwotą wypłaconą i odpowiedzią, czy umowę wykonano w terminie. Ta wiedza nie wraca do planowania. Harmonogram i kosztorys nowej inwestycji powstają z doświadczenia jednej osoby, choć w danych z 18 miesięcy 32% inwestycji wod-kan skończyło się po pierwotnym terminie, a co czwarta przekroczyła wartość umowy.

## Przyjęty zakres
Sektor wodno-kanalizacyjny, zgodnie z zadaniem. Dane:
- publiczne API e-Zamówień (BZP), I 2024–VI 2025,
- TED API v3,
- pliki projektów .xls/.xlsx/.csv,
- dokumenty PDF (z warstwą tekstową) i DOCX.

Rozwiązanie działa lokalnie, bez kont i kluczy. Oceny i prognozy powstają z reguł i metod statystycznych z liczebnością próby. Opcjonalny lokalny model językowy (Qwen2.5-7B przez Ollama) tylko proponuje kategorie dla zmian, których reguły nie przypisały. Jego wnioski są oznaczone i czekają na eksperta.

## Główny scenariusz użytkownika
1. **Import i wzbogacenie.** Specjalista wgrywa plik projektów. System:
   - wykazuje błędy w danych (suma kontrolna NIP, braki, powtórzone numery, nieczytelne kwoty),
   - dopasowuje projekty do postępowań BZP z pewnością i podstawą,
   - pokazuje łańcuch: postępowanie, ogłoszenia, umowa, zmiany, wykonanie.
2. **Kontrola eksperta.** Ekspert przegląda zdarzenia ryzyka (każde z cytatem i numerem ogłoszenia lub stroną dokumentu) i powiązania, od najmniej pewnych. Może je zatwierdzić, poprawić, odrzucić albo oznaczyć jako wzorcowe. Wzorce wracają do kolejnych analiz, katalog edytuje w interfejsie, a historia decyzji jest zapisywana.
3. **Analiza nowej inwestycji.** Użytkownik opisuje inwestycję albo wgrywa PFU w PDF/DOCX. Dostaje:
   - zagadnienia z dokumentu ze stroną,
   - podobne zakończone umowy z uzasadnieniem,
   - ryzyko opóźnienia z rozkładem na cechy,
   - ocenę harmonogramu wobec umów o podobnej wartości (n, czas zalecany),
   - rezerwę kosztową, czerwone flagi z przypadkami i propozycje zapisów umownych z podstawą.

   Wynik zapisuje się jako rekord i eksportuje do JSON.
4. **Monitorowanie.** Dla umów w toku nowe ogłoszenie o zmianie daje alert z istotnością, kwotą i źródłem.

## Dowód, że to działa
- **Test na historii:** 2607 zakończonych inwestycji wod-kan, każda oceniona na cechach znanych w dniu podpisania. Model nie widział ocenianej umowy ani umów jej zamawiającego.
- **Kalibracja:** w piątkach według oceny po terminie skończyło się 15%, 25%, 32%, 42% i 47% umów, przy przewidywaniach 16–50%. Najwyższa piąta: 3,1 razy częściej niż najniższa.
- **Ranking:** AUC 0,65 (90%: 0,64–0,67).
- **Wariant ściśle czasowy** (tylko wyniki opublikowane przed podpisaniem): 1084 umowy, AUC 0,65. Z flagowanych 32% skończyło po terminie, wobec 20% średnio.
- **Koszt:** przedział p10–p90 z podobnych umów trafia w 79% przypadków przy oczekiwanych 80%.
- **Zdarzenia:** w losowej próbie 40 zdarzeń 36 ma kategorię potwierdzoną cytatem. Słabsze kategorie i poprawki opisuje `docs/OCENA-ZDARZEN.md` (ocena asystenta AI, nie eksperta).

## Elementy działające i zaprojektowane

| Działa (sprawdzone na danych, 42 testy automatyczne) | Zaprojektowane, nie zbudowane |
|---|---|
| Pobieranie BZP (zmiany i wykonanie umów), TED, pamięć podręczna, log zapytań, ponowne uruchomienie bez dublowania | OCR skanów (strony bez tekstu są wykrywane i zgłaszane) |
| Import .xls/.xlsx/.csv z automatycznym wykazaniem błędów, dopasowanie projekt↔postępowanie z pewnością | Wczytanie pakietu MFiPR: loader i dopasowanie gotowe, pakiet niewidziany |
| PDF z warstwą tekstową (strona) i DOCX (akapit), zdarzenia z cytatem, deduplikacja | Model językowy w samej analizie nowej inwestycji (dziś tylko propozycje kategorii zmian) |
| Zdarzenia ryzyka z katalogu, wykrywanie błędów danych, wzorce eksperta, opcjonalny lokalny model językowy dla zmian bez kategorii (cytat weryfikowany) | Wdrożenie online dla wielu użytkowników z kontami |
| Panel eksperta, katalog edytowany w UI, historia decyzji | Powiadomienia o alertach (e-mail) |
| Dowód na historii (dwa warianty, kalibracja, przypadki pokazowe) | |
| Analiza nowej inwestycji z opisu lub dokumentu, propozycje zapisów, eksport JSON/CSV | |
| Monitorowanie umów w toku, drugi sektor (drogi) jako dwa pliki JSON | Nowe cechy oceny z ogłoszenia o wyniku: liczba ofert, cena wobec wartości szacunkowej (dane są dociągane, dziś dla części umów) |

## Uruchomienie
```bash
uv run python -m riskminer demo && uv run streamlit run app.py
```
Szczegóły: `README.md`. Architektura i model danych: `docs/ARCHITEKTURA.md`. Scenariusz pokazu: `docs/DEMO.md`. Źródła i licencje: `ZRODLA-I-CYTOWANIA.md`.
