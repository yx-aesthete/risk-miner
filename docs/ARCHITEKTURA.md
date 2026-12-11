# Architektura i model danych

Risk Miner to jeden proces w Pythonie z bazą SQLite i interfejsem Streamlit. Nie wymaga serwera ani klucza API, a modelu językowego używa tylko opcjonalnie. Każdy krok potoku jest osobnym poleceniem (`python -m riskminer <krok>`) i osobnym modułem, więc da się go uruchomić ponownie bez dublowania danych.

## Potok

```mermaid
flowchart LR
  subgraph Źródła
    BZP[API e-Zamówień / BZP<br/>zmiany i wykonanie umów]
    TED[TED API v3<br/>ogłoszenia powyżej progów UE]
    XLS[Rekordy projektów<br/>.xls / .xlsx / .csv]
    DOC[Dokumenty<br/>PDF z tekstem, DOCX]
  end
  subgraph Potok
    ING[ingest<br/>filtr sektora, pamięć podręczna, log zapytań]
    ENR[enrich<br/>łańcuch ogłoszeń po numerach z treści]
    PRJ[projects<br/>walidacja i dopasowanie projekt↔postępowanie]
    DOCS[documents<br/>tekst ze stroną, skany]
    RISK[analyze<br/>zdarzenia z katalogu + wzorce eksperta]
  end
  DB[(SQLite<br/>rekordy ze źródłem)]
  subgraph Wnioski
    SIGN[signing<br/>ocena z dnia podpisania]
    BT[backtest<br/>dowód na historii]
    NEW[analysis + plan_check<br/>nowa inwestycja]
    MON[monitor<br/>umowy w toku]
  end
  EXP[Panel eksperta<br/>zatwierdź · popraw · odrzuć · wzorcowe]
  OUT[Eksport CSV / JSON]
  BZP --> ING --> DB
  TED --> ING
  DB --> ENR --> DB
  XLS --> PRJ --> DB
  DOC --> DOCS --> DB
  DB --> RISK --> DB
  DB --> SIGN --> BT
  SIGN --> NEW
  DB --> NEW
  DB --> MON
  DB <--> EXP
  DB --> OUT
  NEW --> DB
```

Konfiguracja bez kodu:
- `config/sectors/<sektor>.json`: kody CPV, słowa w tytule, wykluczenia, cechy.
- `config/catalog/<sektor>_start.json`: katalog zdarzeń z działaniami i zapisami umownymi.
- `config/config.toml`: zakres dat, ścieżki i opcjonalny model.

Nowy sektor to dwa pliki JSON (przykład: `drogi`).

## Model danych

```mermaid
erDiagram
  project ||--o{ procedure : "obejmuje"
  procedure ||--o{ notice : "ma ogłoszenia"
  procedure ||--o{ contract : "kończy się umowami"
  contract ||--o{ contract_change : "zmiany (aneksy)"
  contract ||--o{ cost_time : "koszty i terminy"
  contract ||--o{ risk_event : "zdarzenia"
  contract_change ||--o{ risk_event : "przyczyna"
  document ||--o{ risk_event : "fragment ze stroną"
  risk_category ||--o{ risk_event : "kategoria"
  contract ||--o{ monitor_alert : "alerty w toku"
  source ||--o{ notice : "źródło"
  source ||--o{ document : "źródło"
  notice ||--o{ notice_ref : "odwołania do innych ogłoszeń"
  link }o--|| project : "projekt↔postępowanie, ogłoszenie↔ogłoszenie"
  review_log }o--|| risk_event : "historia decyzji eksperta"
```

| Tabela | Co trzyma | Identyfikowalność |
|---|---|---|
| `source` | każde źródło: ogłoszenie, plik, ekspert | rodzaj, odwołanie, link, data pobrania |
| `project` | projekt z pliku .xls (np. CST2021) | źródło pliku |
| `procedure` | postępowanie (OCID, numer BZP, zamawiający, CPV) | źródło ogłoszenia |
| `notice` | ogłoszenie BZP/TED z pełną treścią JSON | numer, link, data publikacji |
| `contract` | umowa (wykonawca, NIP, data, wartość, planowany czas) | ogłoszenie o wykonaniu |
| `contract_change` | zmiana umowy (podstawa, przyczyna, kwota) | ogłoszenie o zmianie |
| `cost_time` | wartość, wypłata, Δ kosztu, „w terminie” | `kind`: dane źródłowe albo obliczenie, punkt ogłoszenia |
| `risk_event` | zdarzenie: kategoria, cytat, skutki, pewność, status | numer ogłoszenia + punkt albo plik + strona |
| `link` | powiązanie z metodą, pewnością i uzasadnieniem | status decyzji eksperta |
| `review_log` | kto, kiedy, co zmienił (stara i nowa wartość) | pełna historia |
| `ops_log` | każde zapytanie do API i operacja potoku | czas, parametry, wynik |
| `analysis` | analiza nowej inwestycji jako rekord | tekst wejścia, wynik JSON |
| `backtest_run` | przebiegi testu na historii z przypadkami | tryb, metryki, data |
| `monitor_alert` | alert o zmianie w umowie w toku | numer ogłoszenia, istotność, status |

## Rozróżnienie: dane, obliczenie, wniosek modelu
Każda pozycja wyniku ma pole `kind`, a interfejs pokazuje je kolorem:
- `source`: tekst ogłoszenia lub dokumentu,
- `calc`: reguła, kwantyl, regresja,
- `model`: model językowy (opcjonalny, lokalny; dziś proponuje kategorie zmian bez reguły, każdy wniosek z cytatem sprawdzanym w źródle i do decyzji eksperta).

## Ocena z dnia podpisania (dowód na historii)
- **Metoda:** regresja logistyczna z karą L2 na 7 cechach znanych w dniu podpisania: wartość, tempo wydatków na miesiąc planowanego czasu, UE, „zaprojektuj i wybuduj”, obiekt technologiczny, typ zamawiającego, liczba kodów CPV.
- **Uczenie bez przecieku:** 10 grup po NIP zamawiającego (umowy tego samego zamawiającego nigdy nie trafiają do uczenia) albo wariant ściśle czasowy: uczenie tylko na wynikach opublikowanych przed podpisaniem ocenianych umów (okna po 25 umów według daty podpisania, bez ich zamawiających; umowa bez co najmniej 60 znanych wcześniej wyników nie jest oceniana).
- **Weryfikacja:** fakt z pkt 5.3 ogłoszenia o wykonaniu. Miary: AUC z bootstrapem, precyzja flagi, kalibracja w piątkach, pokrycie przedziału kosztu.

## Skalowanie i bezpieczeństwo
- SQLite w trybie WAL i krótkie transakcje: pobieranie w tle nie blokuje interfejsu. Do kilkudziesięciu tysięcy umów wystarczy. Schemat jest zwykłym SQL, więc przeniesienie na PostgreSQL to zmiana połączenia.
- Brak sekretów i kont: oba API są publiczne. Dane przetwarzane lokalnie (`data_location` w konfiguracji), każde zapytanie w `ops_log`.
- Bez uzależnienia od dostawcy: biblioteki open source, model językowy wymienny w konfiguracji.
