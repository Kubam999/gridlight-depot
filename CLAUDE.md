# GridLight Depot: kontekst dla Claude Code

Projekt na WFEO Hackathon 2027 (Wyzwanie 2, SDG 7), zgłoszenie do 12.12.2026, wysyłka 11.12.
Tani, otwarty zestaw, dzięki któremu mała zajezdnia autobusowa lub ciężarówkowa przechodzi na pojazdy elektryczne na istniejącym przyłączu. Sterownik mierzy pobór całej zajezdni i dzieli wolną moc między ładowane pojazdy.

Najpierw przeczytaj `docs/architektura.md`: moduły, piny, protokół USB, algorytm, kryteria „gotowe”.

## Zasady

- Liczby tylko z `data/params.json`. Nie wpisuj stałych na sztywno w kodzie.
- Logika podziału mocy jest jedna: `sim/gridlight_sim.py` (`allocate`, `simulate`). Planer i sterownik jej używają albo mają kopię sprawdzaną testem na `data/expected_results.json`.
- Po każdej zmianie rdzenia: `pytest -q` w katalogu `sim/`.
- Nie wymyślaj danych zajezdni ani firm. Brakująca liczba zostaje parametrem z opisem „do potwierdzenia”.
- Stanowisko 12 V to model w skali: 1 A = 40 kW, limit 1,0 A, zasilacz 1,5 A, suma trzech wyjść maks. 0,9 A.
- Bezpieczeństwo: tylko 12 V z gotowego zasilacza; nic nie dotyka 230 V.
- Teksty w interfejsie i README po angielsku (zgłoszenie jest po angielsku), komentarze w kodzie mogą być po polsku.
- Repozytorium będzie publiczne na licencji MIT: żadnych kluczy, haseł ani danych firm w kodzie. Dane od firm trzymamy na wspólnym Google Drive.

## Sprzęt

ESP32-C3 SuperMini (2 szt.), INA219, 3× IRLZ44N z rezystorami 220 Ω i 10 kΩ, taśma LED 12 V 5050, zasilacz 12 V 1,5 A, płytka stykowa, przełącznik (warsztat), laptop (MacBook Air M1).
