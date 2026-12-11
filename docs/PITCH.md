# Pitch 5 min + 5 min pytań (finał, niedziela 15:15)

Zasada: najpierw dowód, potem funkcje. Każda liczba poniżej pochodzi z bazy i z zakładki „Dowód na historii”.

## Scenariusz (5:00)

**0:00–0:40 · Problem**
„W Polsce co roku podpisuje się tysiące umów na wodociągi i kanalizację. W naszych danych z 18 miesięcy co trzecia skończyła się po pierwotnym terminie, a co czwarta przekroczyła wartość umowy. Przyczyny są opisane w publicznych ogłoszeniach o zmianach i wykonaniu umów. Nikt ich jednak nie zbiera i nie wykorzystuje, kiedy planuje następną inwestycję.”

**0:40–1:00 · Rozwiązanie jednym zdaniem**
„Risk Miner sam buduje bazę doświadczeń z ogłoszeń BZP i TED i mówi planującemu, co poszło źle w podobnych inwestycjach. Każde zdanie ma źródło, a ekspert ma ostatnie słowo.”

**1:00–2:00 · Dowód (zakładka „Dowód na historii”)**
„Sprawdziliśmy, czy to działa, zanim zbudowaliśmy resztę. 2607 zakończonych umów oceniliśmy tak, jakbyśmy znali tylko dzień podpisania: wartość, planowany czas, finansowanie, zakres. Model nie widział ani tej umowy, ani umów jej zamawiającego. Najwyżej oceniona piąta umów skończyła po terminie 3,1 razy częściej niż najniżej oceniona: 47% wobec 15%. Szare słupki to przewidywania, czerwone to fakty z ogłoszeń o wykonaniu. Prawie się pokrywają. A tu przypadek: wysoka ocena w dniu podpisania, potem roboty dodatkowe, przedłużenie terminu i wzrost kosztu, każde zdanie z numerem ogłoszenia.”

**2:00–3:30 · Demo: nowa inwestycja (zakładka „Nowa inwestycja”)**
„Gmina planuje kanalizację za 6 mln zł. Wgrywam program funkcjonalno-użytkowy w PDF. System wskazuje zagadnienia ze stroną: grunty na stronie 2, uzgodnienia z zarządcą drogi. Plan zakłada 10 miesięcy. Wśród 672 umów o podobnej wartości to mniej niż u trzech czwartych z nich. Ryzyko opóźnienia wynosi 60% wobec średnich 32%, a czas zalecany to 17 miesięcy. Do tego rezerwa na zmiany i propozycje zapisów umownych, każda z podstawą: liczbą z historii albo kategorią z katalogu eksperckiego. Wynik to rekord w bazie i plik JSON.”

**3:30–4:15 · Ekspert i dane (zakładki „Panel eksperta”, „Baza przypadków”)**
„Ekspert zatwierdza, poprawia albo odrzuca każdy wniosek. Może też oznaczyć wzorzec, który wraca do kolejnych analiz. Import pliku projektów sam wykazuje błędy: złą sumę kontrolną NIP, brak NIP, nieczytelną kwotę. Dopasowuje projekty do postępowań z pewnością i podstawą. Łańcuch przypadku pokazuje projekt, postępowanie, umowę, zmiany i wykonanie z linkami do BZP.”

**4:15–4:45 · Wdrożenie**
„Działa lokalnie, na publicznych API bez klucza, a jedyne dane osobowe to nazwy i NIP-y wykonawców, w tym jednoosobowych firm, jawne w ogłoszeniach publicznych. Nowy sektor to dwa pliki konfiguracji: drogi uruchomiliśmy bez zmiany kodu. Monitorowanie wystawia alert, gdy w trwającej umowie pojawi się nowa zmiana.”

**4:45–5:00 · Prośba**
„Prosimy o pilotaż z katalogiem ekspertów MFiPR i pakietem projektów. Loader jest gotowy, a każdy zatwierdzony wniosek poprawia kolejne analizy.”

## Pytania jury i odpowiedzi

| Pytanie | Odpowiedź |
|---|---|
| Czy system działający wtedy by to przewidział? | Tak. Wariant ściśle czasowy uczy się tylko na wynikach opublikowanych przed podpisaniem: 1084 umowy, AUC 0,65, z flagowanych 31% po terminie wobec 20% średnio. Gdy wyników jest za mało, system pokazuje „za mało przypadków” zamiast liczby. |
| Skąd dane i czy są aktualne? | Publiczne API e-Zamówień (BZP) i TED, bez klucza. `ingest` dokłada nowe dni, ponowne uruchomienie nie dubluje danych, każde zapytanie jest w logu. Demo ma migawkę I 2024–VI 2025. |
| RODO, gdzie działa model? | Dane to ogłoszenia publiczne (nazwy i NIP-y wykonawców, w tym jednoosobowych firm, są jawne z mocy Pzp). Wszystko liczy się lokalnie i nic nie wychodzi na zewnątrz. Ocena ryzyka to regresja logistyczna uczona na miejscu. Opcjonalny model językowy też działa lokalnie (Ollama) i tylko proponuje kategorie, które zatwierdza ekspert. |
| Czy to czarna skrzynka? | Nie. 7 cech z nazwami po polsku, wagi widoczne w zakładce dowodu, każda ocena ma rozkład „dlaczego”. |
| Dlaczego AUC tylko 0,65? | Bo uczciwie: tylko dane z dnia podpisania i bez przecieku przez zamawiającego. To realna różnica: 3,1 raza więcej opóźnień w najwyższej piątce. Ma ona służyć do ustawienia buforów i rezerw, a nie do wyroku na umowie. Przewidywania są skalibrowane: 50% przewidziane, 47% faktycznie. |
| Ile kosztuje utrzymanie? | Jeden proces Python i plik SQLite, bez licencji i bez płatnych API. Aktualizacja to jedno polecenie dziennie. |
| Co z dokumentami i skanami? | PDF z warstwą tekstową (ze stroną) i DOCX (z akapitem) działają. Skany są wykrywane i zgłaszane, OCR jest zaprojektowany jako następny krok. |
| Co zbudowaliście tutaj, a co było wcześniej? | Cały kod powstał na hackathonie. Biblioteki open source, dane i licencje są wymienione w ZRODLA-I-CYTOWANIA.md. |
| Czym różnicie się od dashboardów zamówień? | Dashboard pokazuje, co się stało. My mierzymy, czy ocena z dnia podpisania przewiduje, co się stanie, i pokazujemy to na tysiącach umów z przypadkami. |
