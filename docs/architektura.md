# Architektura GridLight Depot

Kontrakt między częściami projektu. Zmiany w protokole, pinach albo parametrach najpierw tutaj, potem w kodzie.

## Części

| Moduł | Katalog | Co robi | Język |
| --- | --- | --- | --- |
| Rdzeń i symulacja | `sim/` | podział mocy (`allocate`), symulacja okna ładowania, tryb bezpieczny, bilans tygodniowy baterii, trzy ścieżki; jedna implementacja dla wszystkich | Python |
| Firmware | `firmware/` | ESP32-C3-Zero-M: odczyt ACS712 (ADC), PWM na 3 kanałach, wyłącznik główny i alarm, JSON po USB, stan bezpieczny | Arduino (C++) |
| Sterownik | `controller/` | laptop: pętla co ok. 200 ms, wyliczenie poboru budynku, podział, komendy do ESP32, log CSV | Python |
| Panel na żywo | `controller/` lub `planner/` | strona z wykresem poboru, otwierana z telefonu przez kod QR na makiecie | Python + web |
| Planer | `planner/` | strona: pojazdy, przebiegi, postój, przyłącze → ile się mieści, harmonogram, zima, trzy ścieżki | dowolny (Streamlit albo JS) |
| Strona projektu | `planner/` lub osobno | jeden link: wideo, planer, model 3D, repo, studium | statyczna strona |

Zasada: planer i sterownik nie mają własnej logiki podziału, tylko wołają rdzeń (albo jego wierną kopię w JS, sprawdzaną testem na `data/expected_results.json`).

## Skala stanowiska

- 1 A na stole = 40 kW w zajezdni. Limit „przyłącza” to 1,0 A; „przyłącze” wyłącza się, gdy pobór przekracza 1,0 A dłużej niż 1 s.
- Nastawa sterownika 38 kW = 0,95 A (2 kW zapasu do limitu).
- Wyjście ładowarki maks. 15 kW = 0,375 A. Biuro 5 kW = 0,125 A, warsztat +15 kW = 0,375 A.
- Wszystkie te liczby w amperach liczy `sim.bench_values` z `data/params.json`.
- Taśma 5050 12 V: ok. 1,2 A/m. Stanowisko: 2×15 cm na wyjście, ok. 10 cm biuro, ok. 31 cm warsztat.
- Zasilacz 1,5 A. Firmware nie pozwala, żeby szacowany prąd trzech wyjść przekroczył 0,9 A. Bez bezpiecznika: zasilacz sam ogranicza prąd, a zabezpieczenie „przyłącza” robi program.

## Piny ESP32-C3-Zero-M (decyzja z 24.11, sprawdzić na płytce przed pierwszym podłączeniem)

Ten sam układ ESP32-C3 co SuperMini, ale z fabrycznie przylutowanymi pinami. Druga płytka to ładowarka z OCPP albo zapas.

| Funkcja | GPIO |
| --- | --- |
| PWM wyjście 1 (autobus 1) | 3 |
| PWM wyjście 2 (autobus 2) | 4 |
| PWM wyjście 3 (autobus 3) | 5 |
| Wyłącznik główny biura i warsztatu (4. IRLZ44N) | 1 |
| Wyjście ACS712 przez dzielnik 10 kΩ / 10 kΩ (ADC) | 0 |
| Dioda alarmu przez 220 Ω | 6 |
| Wolny | 7 |
| Wbudowana dioda RGB, tylko status | 10 |

Nie używamy GPIO 2, 8 i 9: to piny konfiguracyjne przy starcie (GPIO 9 to przycisk BOOT), a rezystor 10 kΩ do masy na bramce mógłby zablokować uruchomienie. PWM ok. 5 kHz, rozdzielczość 10 bit. Wgrywanie programu: przytrzymać BOOT, podłączyć kabel USB-C, puścić.

## Tor prądu

Zasilacz 12 V → gniazdo DC z zaciskami → ACS712 (IP+ → IP−) → szyna +12 V → wszystkie taśmy LED.

- Taśmy trzech stanowisk → dren IRLZ44N sterowanego PWM → źródło → masa.
- Taśmy biura i warsztatu → dren czwartego IRLZ44N (wyłącznik główny, GPIO 1, normalnie stale włączony) → masa. Warsztat ma w torze ręczny przełącznik, więc sterownik tego poboru nie kontroluje, tylko widzi go w pomiarze.
- Bramki: GPIO → 220 Ω → bramka, 10 kΩ bramka–masa.
- ACS712 zasilany z pinu 5V płytki. Jego wyjście idzie przez dzielnik 10 kΩ / 10 kΩ na GPIO 0, bo ESP32-C3 mierzy tylko do ok. 2,5 V.
- Masa ESP32 wspólna z masą 12 V.
- Bez lutowania: taśmy przez złączki zatrzaskowe, dłuższe odcinki przewodem 2×0,5 mm² przez WAGO.

Gdy pobór przekracza 1,0 A dłużej niż 1 s, program wyłącza wszystkie cztery tranzystory i zapala diodę alarmu. Propozycja do potwierdzenia: robi to firmware, a nie laptop, żeby zabezpieczenie nie zależało od łącza USB.

## Protokół USB (ESP32 ↔ laptop)

JSON, jedna linia na wiadomość, USB CDC, 115200.

- ESP32 → laptop, 10 razy na sekundę: `{"t":12345,"i":0.98,"ok":true,"duty":[0.78,0.78,0.78]}`
  - `i` prąd przyłącza [A], średnia z wielu próbek ACS712, więc przy PWM to średni prąd. ACS712 nie mierzy napięcia, więc pola `v` już nie ma.
  - `ok` false, gdy odczyt jest niewiarygodny. Propozycja do sprawdzenia na stanowisku: średnia poza zakresem od −0,2 A do 1,6 A (zasilacz daje najwyżej 1,5 A). Odłączony przewód OUT czujnika daje ok. −13 A, bo dzielnik ściąga wejście do 0 V; to scena awarii czujnika na filmie.
- Laptop → ESP32: `{"duty":[0.78,0.78,0.78]}` (0..1 na kanał).
- Brak komendy przez 3 s → firmware ustawia `SAFE_DUTY` na wszystkich kanałach: (nastawa − biuro − warsztat) / 3 = (38 − 20) / 3 = 6 kW na wyjście, czyli 0,15 A. Firmware nie zna profilu budynku, więc liczy z najgorszego przypadku.

## Algorytm sterownika (laptop)

1. Odczyt `i` z ESP32. Przerwę w odczycie do 60 s przetrzymujemy na ostatniej wartości. Dłuższa awaria (`ok` = false): tryb bezpieczny z profilu godzinowego, budynek = najwyższy pobór o tej godzinie z ostatnich 7 dni + 3 kW; bez historii najgorszy przypadek (20 kW). W trybie bezpiecznym zawsze alarm. Funkcja: `sim.safe_building_kw`.
2. Pobór budynku = `i` − Σ(kalibracja_k × duty_k). Kalibracja: prąd kanału przy duty 1,0, mierzony raz na starcie. Ten pomiar zapisujemy co godzinę do profilu (maksimum z 7 dni).
3. Wolna moc = nastawa (38 kW = 0,95 A) − budynek.
4. Podział: `sim.allocate(...)` w jednostkach stanowiska.
5. duty_k = prąd_k / kalibracja_k, obcięte do 0..1 i do limitu sumy 0,9 A.
6. Log CSV: czas, i, budynek, duty, tryb. Z niego wykres model kontra pomiar.

Tryby do porównania na filmie: `ctl` (sterownik), `s10` (stały 3×10 kW; program symuluje zadziałanie zabezpieczenia, gdy `i` > 1,0 A dłużej niż 1 s), `s67` (stały na najgorszy przypadek). Warianty trybu bezpiecznego (`najgorszy`, `ostatni_pomiar`, `profil`) porównuje tabela `tryb_bezpieczny` w `data/expected_results.json`.

## Kryteria „gotowe”

- `pytest -q` przechodzi: symulacja daje liczby z `data/expected_results.json`.
- Na stanowisku pobór trzyma limit; po włączeniu warsztatu wraca pod limit w mniej niż 1 s.
- Odłączony czujnik albo laptop: tryb bezpieczny w ciągu 3 s.
- Z logu da się zrobić wykres model kontra pomiar z jedną liczbą błędu.
- Planer liczy trzy przypadki: zajezdnia autobusowa, przewoźnik, zajezdnia poza Europą.

## Opcja: prawdziwe OCPP 1.6J

Laptop jako serwer (biblioteka `ocpp` w Pythonie), drugi ESP32-C3 jako ładowarka z trzema złączami (MicroOcpp), limity przez `SetChargingProfile`. Tylko jeśli wersja USB działa do 3.12.

## Harmonogram kodu

| Kiedy | Co |
| --- | --- |
| do 26.11 | rdzeń i testy, szkielet sterownika na symulowanym stanowisku, firmware napisany |
| 27.11–2.12 | firmware na płytce, kalibracja, pętla na stanowisku, stan bezpieczny, log |
| do 5.12 | planer, panel na żywo z kodem QR, strona projektu |
| 3–5.12 | opcjonalnie OCPP |
| 6–8.12 | nagranie, kod zamrożony |
| do 10.12 | README, repo publiczne |
