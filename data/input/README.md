# Dane wejściowe projektów

`projekty-demo.csv` to **plik demonstracyjny**, nie dane MFiPR. Projekty odpowiadają prawdziwym postępowaniom z BZP
(beneficjenci, NIP, miejscowości z ogłoszeń), ale tytuły, wartości i daty są sformułowane jak w zestawieniu projektów,
żeby pokazać dopasowanie przybliżone. Celowo zawiera błędy, które system ma sam wykazać:
błędna suma kontrolna NIP (DEMO-03), brak NIP (DEMO-04, DEMO-07), nieczytelna wartość (DEMO-05),
powtórzony numer projektu (drugi DEMO-05) i projekt bez NIP i bez numeru postępowania (DEMO-07): przy danych z 2025 bez odpowiednika, a po dociągnięciu historii z 2024 system sam odnajduje jego postępowanie (modernizacja SUW w gminie Kozłowo) z pewnością 80% i podstawą do decyzji eksperta.
Pakiet MFiPR (.xls) wczytuje się tym samym poleceniem: `python -m riskminer projects <plik>`.

`pfu-demo.pdf` to **dokument demonstracyjny** (zmyślony program funkcjonalno-użytkowy, 3 strony z warstwą tekstową,
tekst bez polskich znaków, bo plik jest składany bez zewnętrznych czcionek). W zakładce „Nowa inwestycja” można go
dołączyć zamiast opisu: system odczyta wartość i czas, a z treści wskaże zagadnienia ze stroną (warunki gruntowe,
uzgodnienia, braki inwentaryzacji).
