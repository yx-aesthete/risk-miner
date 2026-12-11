# Scenariusz demo (2 min na żywo, film do 3 min)

Przygotowanie (przed pokazem, 1 min):
```bash
uv run python -m riskminer demo && uv run streamlit run app.py
```
Pliki do pokazu: `data/input/projekty-demo.csv` (projekty z celowymi błędami) i `data/input/pfu-demo.pdf` (dokument nowej inwestycji).

| Czas | Ekran | Co mówię | Co klikam |
|---|---|---|---|
| 0:00–0:15 | „Dowód na historii” | „Zanim pokażę funkcje: czy to działa? System ocenił 2607 zakończonych umów wod-kan z BZP na danych z dnia podpisania. Najwyżej oceniona piąta skończyła po terminie 3,1 razy częściej niż najniżej oceniona. Słupki przewidziane i faktyczne są prawie równe.” | wskazuję nagłówek i wykres |
| 0:15–0:30 | ten sam, przypadek pokazowy | „Przykład z góry listy: wysoka ocena w dniu podpisania, a potem, w cytatach z ogłoszeń, przyczyny opóźnienia i wzrost kosztu. Każde zdanie ma numer ogłoszenia.” | rozwijam pierwszy przypadek |
| 0:30–0:55 | „Zasilanie danych” → import | „Ścieżka 1, import i wzbogacenie. Wgrywam plik projektów. System sam wykazuje błędy: zła suma kontrolna NIP, brak NIP, nieczytelna kwota, powtórzony numer. Dopasowuje projekty do postępowań BZP z pewnością i podstawą.” | wgrywam `projekty-demo.csv` |
| 0:55–1:10 | „Baza przypadków” | „Łańcuch przypadku: projekt, postępowanie z OCID, umowa, zmiany z przyczynami, oś czasu z linkami do ogłoszeń.” | wybieram umowę z listy |
| 1:10–1:20 | „Panel eksperta” | „Każdy wniosek czeka na decyzję. Zatwierdzam, poprawiam kategorię albo oznaczam jako wzorcowe, a wzorzec wraca do kolejnych analiz. Historia decyzji jest zapisywana.” | „Popraw”, potem „Wzorcowe” |
| 1:20–1:50 | „Nowa inwestycja” | „Ścieżka 2, nowa inwestycja. Wgrywam PFU w PDF. System wskazuje zagadnienia ze stroną: grunty na str. 2, uzgodnienia na str. 2. Plan: 6 mln zł w 10 miesięcy, krótszy niż u 3/4 podobnych umów. Ryzyko opóźnienia około 60% wobec 32% średnio, czas zalecany około 17 miesięcy, z liczebnością próby. Do tego rezerwa kosztowa i propozycje zapisów umownych, każda z podstawą.” | wgrywam `pfu-demo.pdf`, „Analizuj” |
| 1:50–2:00 | ten sam | „Wynik to rekord w bazie i plik JSON. Całą bazę eksportuję do CSV i JSON.” | „Pobierz wynik (JSON)” |

Pytania zapasowe (do Q&A):
- **Czy system działający wtedy by to przewidział?** Tak, wariant ściśle czasowy uczy się tylko na wynikach opublikowanych przed podpisaniem: 1084 umowy, AUC 0,65, flagowani 31% po terminie wobec 20%.
- **Skąd dane?** Publiczne API e-Zamówień i TED, bez klucza. Pobieranie powtarzalne, każde zapytanie w logu.
- **Czy to czarna skrzynka?** Nie. Regresja logistyczna na 7 cechach, każda ocena ma rozkład na cechy, a wagi widać w zakładce dowodu.
- **Inny sektor?** Dwa pliki JSON. Przykład drogowy: `RISKMINER_SECTOR=drogi`.
- **Monitorowanie?** Zakładka „Monitorowanie”: nowe ogłoszenie o zmianie umowy w toku daje alert z istotnością i źródłem.
