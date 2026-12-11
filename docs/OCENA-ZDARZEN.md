# Trafność zdarzeń ryzyka: ocena na próbie

## Co mierzymy
Zdarzenie ryzyka to kategoria katalogu przypisana regułą do przyczyny zmiany umowy (pkt 5.3) albo jej opisu (pkt 5.4), z cytatem jako dowodem. Za trafne uznajemy zdarzenie, którego kategorię potwierdza sam cytat.

## Metoda i ograniczenia
- **Kto ocenia.** Ocenę wykonał asystent AI, a nie ekspert MFiPR. To szacunek do kalibracji katalogu, nie wynik walidacji eksperckiej. Docelowo tę rolę pełni panel eksperta: każde zatwierdzenie i odrzucenie zostaje w `review_log` i daje prawdziwą miarę trafności.
- **Próba 1, losowa.** 40 zdarzeń z przyczyn zmian w inwestycjach wod-kan (ziarno 2026), oceniane na cytacie: **36/40 trafnych (90%)**. Cała ta próba przypada na częste kategorie (roboty dodatkowe, termin, dokumentacja, grunt).
- **Próba 2, warstwowa.** Po 5 zdarzeń na kategorię (ziarno 11), żeby zobaczyć rzadkie kategorie:

| Kategoria | Trafne w próbie | Zdarzeń z przyczyn zmian | Najczęstszy błąd → poprawka |
|---|---|---|---|
| Roboty dodatkowe | 5/5 | 190 | — |
| Dostawy (nowa) | 5/5 | 9 | — |
| Administracyjne (nowa, poza ryzykiem) | 5/5 | 9 | — |
| Dokumentacja | 4/5 | 72 | procedury formalne opisane obok dokumentacji |
| Ograniczenie zakresu | 4/5 | 31 | lista remontów bez zmniejszenia zakresu |
| Pogoda | 3/5 | 26 | „deszcz” w „kanalizacji deszczowej”, „powód” w „spowodowana” → usunięte |
| Warunki gruntowe | 3/5 | 45 | „grunt” w „nieruchomościach gruntowych” → tylko wyrażenia o gruncie i wodach |
| Waloryzacja | 3/5 | 10 | formuła „wzrost ceny … nie przekracza 50%” → zawężone słowa |
| Formalno-prawne | 2/5 | 72 | „zgod” w „zgodnie z”, „decyzj” w „podjęto decyzję”, „zarządc” → zawężone |
| Wykonawca | 1/5 | 2 | „podwykonawca”, „odstąpił od montażu” → tylko odstąpienie od umowy |

## Co zmieniliśmy po ocenie
- **Słowa w katalogu startowym:** usunięte wzorce, które dawały fałszywe trafienia. W całej bazie (wszystkie umowy) zdarzeń „pogoda” było 172, a po poprawkach jest 69. Pokazuje to skalę wcześniejszych fałszywych trafień.
- **Brakujące wyrażenia:** dopisane „roboty konieczne”, „protokół konieczności”, „zwiększenie zakresu”, „prolongata”.
- **Nowe kategorie:** „Dostawy” oraz „Administracyjne”, czyli zmiana kierownika budowy czy harmonogramu płatności. Kategoria administracyjna jest rejestrowana, ale nie liczy się do flag ani alertów.
- **Odświeżanie katalogu:** `load_catalog` odświeża tylko kategorie startowe, których ekspert nie edytował. Edycje eksperta zostają.

## Pokrycie
- 87,0% zmian umów w inwestycjach wod-kan ma kategorię z reguł (409 z 470), a 96,2% razem z wnioskami modelu (452 z 470).
- Zmiany bez kategorii nie znikają: widać je w łańcuchu przypadku, a ekspert może dodać zdarzenie albo oznaczyć wzorzec, który obejmie podobne zmiany w kolejnych analizach.

## Poprawki po drugim przeglądzie kodu
- **Skutek czasowy:** skrócenie terminu i „kara wzrasta o 10 dni” nie są już liczone jako przedłużenie. Data aneksu nie jest brana za nowy termin. Dodane jednostki „rok” i „lata”, a obie jednostki w „z X na Y” muszą się zgadzać.
- **Słowa katalogu:** „pogod” łapało „pogodzenie”, „ujemn” łapało „ujemny wynik”, „zgody” łapało „zgody stron”. Wszystkie zawężone do konkretnych wyrażeń.
- **Bez duplikatów:** gdy model albo ekspert zaproponował już daną kategorię dla zmiany, reguła nie dodaje jej drugi raz.

## Wnioski modelu językowego (opcjonalne)
- **Zakres:** dla 55 zmian bez kategorii z reguł lokalny model Qwen2.5-7B (Ollama) zaproponował 43 kategorie. Walidacja odrzuciła 4: cytat nieobecny w źródle albo nieznana kategoria. W 8 przypadkach model sam odpowiedział, że żadna kategoria nie pasuje.
- **Trafność:** w próbie 10 propozycji ok. 6 było sensownych. Typowe błędy to „ograniczenie zakresu” przy zaprzeczeniu („nie zmniejszają”) i przy niejasnej „zmianie zakresu”.
- **Porównanie modeli:** mniejszy model gemma3:4b wypadł wyraźnie gorzej (ok. 1 z 4).
- **Oznaczenie:** dlatego wnioski modelu mają pewność 50%, oznaczenie „wniosek modelu” i czekają na eksperta. W panelu są wśród najmniej pewnych, więc ekspert widzi je najpierw.

## Wniosek do pitchu
Reguły dają wysoką trafność w częstych kategoriach (roboty dodatkowe, termin, dostawy) i słabszą w rzadkich. Dlatego każde zdarzenie ma cytat, pewność i status „do decyzji eksperta”, a interfejs pokazuje najpierw najmniej pewne.
