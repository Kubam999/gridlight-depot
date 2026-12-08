# GridLight Depot: kontekst dla Claude Code

Projekt na WFEO Hackathon 2027 (Wyzwanie 2, SDG 7), zgłoszenie do 12.12.2026, wysyłka 11.12.
Tani, otwarty zestaw, dzięki któremu mała zajezdnia autobusowa lub ciężarówkowa przechodzi na pojazdy elektryczne na istniejącym przyłączu. Sterownik mierzy pobór całej zajezdni i dzieli wolną moc między ładowane pojazdy.

Najpierw przeczytaj `docs/architektura.md`: moduły, piny, protokół USB, algorytm, kryteria „gotowe”.

## Zasady

- Liczby tylko z `data/params.json`. Nie wpisuj stałych na sztywno w kodzie.
- Logika podziału mocy jest jedna: `sim/gridlight_sim.py` (`allocate`, `simulate`). Planer i sterownik jej używają albo mają kopię sprawdzaną testem na `data/expected_results.json`.
- Po każdej zmianie rdzenia: `pytest -q` w katalogu `sim/`.
- Pliki generowane (`data/expected_results.json`, `data/demo/*.json`, `data/profil_budynku.json`, `data/plan_referencyjny.json`) odtwarzaj skryptem, nie edytuj ręcznie: `python sim/gridlight_sim.py --json > data/expected_results.json`, `python sim/demo.py` i `python sim/planer.py --json > data/plan_referencyjny.json` (z katalogu repo).
- Strona projektu (`site/`) nie ma liczb wpisanych na sztywno: treść w `index.html`, każdą liczbę wstawia `app.js` z plików danych (`site/README.md`).
- Nie wymyślaj danych zajezdni ani firm. Brakująca liczba zostaje parametrem z opisem „do potwierdzenia”.
- Stanowisko 12 V to model w skali: 1 A = 40 kW, limit 1,0 A, nastawa 0,95 A, zasilacz 1,5 A, suma trzech wyjść maks. 0,9 A.
- Przekroczenie mocy umownej (ponad 40 kW) to nie wyłączenie: zabezpieczenie 63 A wyłącza dopiero od 1,45 × In (ok. 63 kW). Wyłączenie na stanowisku po 1 s powyżej 1,0 A to model strażnika mocy, nie bezpiecznika.
- Piny: PWM na GPIO 3, 4, 5; ACS712 A (pomiar sterownika) na GPIO 0, ACS712 B (strażnik mocy, „po stronie operatora”) na GPIO 1; dioda alarmu GPIO 6; wyłącznik główny GPIO 7. Wyłączenie robi firmware z czujnika B.
- Bezpieczeństwo: tylko 12 V z gotowego zasilacza; nic nie dotyka 230 V.
- Teksty w interfejsie i README po angielsku (zgłoszenie jest po angielsku), komentarze w kodzie mogą być po polsku.
- Repozytorium będzie publiczne na licencji MIT: żadnych kluczy, haseł ani danych firm w kodzie. Dane od firm trzymamy na wspólnym Google Drive.

## Sprzęt

Zamówienie z 24.11, bez lutowania: ESP32-C3-Zero-M (2 szt., piny przylutowane), czujnik prądu ACS712 5 A (zmontowany moduł, 2 szt.: pomiar sterownika i niezależny strażnik mocy, każdy przez dzielnik 10 kΩ / 10 kΩ), 5× IRLZ44N (3 wyjścia PWM, wyłącznik główny, zapas) z rezystorami 220 Ω i 10 kΩ, czerwona dioda alarmu, taśma LED 12 V 5050, zasilacz 12 V 1,5 A z gniazdem DC z zaciskami, płytka stykowa, przełącznik (warsztat), złączki do taśm i WAGO, multimetr, laptop (MacBook Air M1).
