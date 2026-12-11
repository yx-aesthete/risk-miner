# Źródła, cytowania i licencje

Wymóg HackNation (FAQ, pyt. 11; regulamin Z5): wcześniej ukończone lub zewnętrzne zasoby, narzędzia i repozytoria trzeba rzetelnie wymienić.

## Dane publiczne
| Źródło | Adres | Do czego | Warunki |
|---|---|---|---|
| e-Zamówienia / BZP, publiczne API ogłoszeń | https://ezamowienia.gov.pl/mo-board/api/v1/notice | ogłoszenia o zamówieniu, wyniku, zmianie i wykonaniu umowy | informacja publiczna |
| TED, API v3 | https://api.ted.europa.eu/v3/notices/search | ogłoszenia powyżej progów UE | dane otwarte UE |
| Pakiet MFiPR (HackNation 2026) | po publikacji przez organizatora | rekordy ok. 20 projektów wod-kan, katalog zdarzeń | na warunkach organizatora |

## Biblioteki
| Biblioteka | Licencja | Do czego |
|---|---|---|
| Python 3.12, biblioteka standardowa (sqlite3, urllib, tomllib) | PSF | rdzeń, baza, pobieranie |
| Streamlit | Apache-2.0 | interfejs |
| pandas | BSD-3-Clause | tabele w interfejsie |
| xlrd | BSD-3-Clause | odczyt plików .xls z rekordami projektów |
| openpyxl | MIT | odczyt plików .xlsx |
| truststore | MIT | weryfikacja TLS przez magazyn certyfikatów systemu |
| NumPy | BSD-3-Clause | regresja logistyczna oceny z dnia podpisania (własna implementacja metody Newtona) |
| pypdf | BSD-3-Clause | tekst z PDF strona po stronie |
| python-docx | MIT | tekst z DOCX (akapity i tabele) |
| pytest | MIT | testy |
| uv (Astral) | MIT/Apache-2.0 | środowisko i zależności |

## Modele w działającym rozwiązaniu
- **Qwen2.5-7B-Instruct** (Alibaba Qwen, licencja Apache-2.0), uruchamiany lokalnie przez **Ollama** (MIT). Opcjonalny: proponuje kategorie katalogu dla zmian umów, których reguły nie przypisały (polecenie `model-classify`). Każdy wniosek ma cytat sprawdzany dosłownie w źródle i status „do decyzji eksperta”. Bez modelu system działa w pełni na regułach.
Poza opcjonalnym modelem lokalnym brak modeli zewnętrznych. Ocena ryzyka z dnia podpisania to regresja logistyczna (metoda statystyczna, 7 cech) uczona na miejscu na danych BZP, bez czarnej skrzynki. Zdarzenia z reguł katalogu. Model językowy (opcjonalny) wybierany w `config/config.toml`.

## Narzędzia użyte do wytwarzania kodu i materiałów
- Playwright (Apache-2.0): zrzuty ekranu, druk prezentacji do PDF, nagranie filmu demonstracyjnego.
- FFmpeg (LGPL/GPL): konwersja nagrania do MP4.
- Altair / Vega-Lite (BSD-3-Clause), przez Streamlit: wykres kalibracji w interfejsie.
