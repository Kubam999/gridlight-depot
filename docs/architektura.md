# Architektura GridLight Depot

Kontrakt między częściami projektu. Zmiany w protokole, pinach albo parametrach najpierw tutaj, potem w kodzie.

## Części

| Moduł | Katalog | Co robi | Język |
| --- | --- | --- | --- |
| Rdzeń i symulacja | `sim/` | podział mocy (`allocate`), symulacja okna ładowania, tryb bezpieczny, bilans tygodniowy baterii, trzy ścieżki; jedna implementacja dla wszystkich | Python |
| Firmware | `firmware/` | ESP32-C3-Zero-M: odczyt dwóch ACS712 (ADC), PWM na 3 kanałach, wyłącznik główny, strażnik mocy i alarm, JSON po USB, stan bezpieczny | Arduino (C++) |
| Sterownik | `controller/` | laptop: pętla co ok. 200 ms, wyliczenie poboru budynku, podział, komendy do ESP32, log CSV | Python |
| Panel na żywo | `controller/` lub `planner/` | strona z wykresem poboru, otwierana z telefonu przez kod QR na makiecie; tryb demo z `data/demo/` (format w `controller/README.md`) | Python + web |
| Planer | `planner/` | strona: pojazdy, przebiegi, postój, przyłącze → ile się mieści, harmonogram, zima, trzy ścieżki z kosztami, ustawienia sterownika; logika w `sim/planer.py` (jedno wejście, format w `planner/README.md`) | dowolny (Streamlit albo JS) |
| Strona projektu | `site/` | jeden link: problem, zasada działania, wyniki, koszty, model 3D, stanowisko, ograniczenia, zespół, repo; liczby tylko z plików danych (`site/README.md`) | statyczna strona (HTML, CSS, JS) |

Zasada: planer i sterownik nie mają własnej logiki podziału, tylko wołają rdzeń (albo jego wierną kopię w JS, sprawdzaną testem na `data/expected_results.json`).

## Skala stanowiska

- 1 A na stole = 40 kW w zajezdni. Limit „przyłącza” to 1,0 A, czyli moc umowna 40 kW.
- Gdy pobór przekracza 1,0 A dłużej niż 1 s, stanowisko wyłącza wszystko. To model strażnika mocy ustawionego na moc umowną, a nie bezpiecznika. Prawdziwe zabezpieczenie przedlicznikowe 63 A zadziała pewnie dopiero od 1,45 × 63 A, czyli ok. 63 kW (w skali 1,58 A, więcej niż daje zasilacz 1,5 A).
- Dlatego symulacja rozdziela dwa zdarzenia: przekroczenie mocy umownej (pobór ponad 40 kW; liczymy energię i czas ponad limitem, pola `przekroczenie_kwh` i `przekroczenie_h`) i wyłączenie (pobór ponad `sim.trip_kw`, ok. 63 kW). Stały podział 3×10 kW ze skokiem w warsztacie to w symulacji 2 h na 125% mocy umownej, a na stanowisku zadziałanie strażnika mocy po 1 s.
- Nastawa sterownika 38 kW = 0,95 A (2 kW zapasu do limitu).
- Wyjście ładowarki maks. 30 kW = 0,75 A (ładowarka Alfen DC Charger 30 kW, decyzja z 25.11; model i karta katalogowa w `data/params.json`, sekcja `ladowarka`). Biuro 5 kW = 0,125 A, warsztat +15 kW = 0,375 A.
- Taśma jednego wyjścia (2×15 cm, ok. 0,36 A) pokaże najwyżej ok. 14 kW. W głównych scenach wyjście bierze 11 kW (0,275 A); więcej dostaje tylko jeden lub dwa autobusy, gdy reszta skończyła albo jeszcze nie przyjechała (późny powrót: 16,5 kW). Do decyzji przy budowie stanowiska: dłuższe taśmy albo zgoda, że stanowisko obcina wyjście do ok. 14 kW (suma trzech wyjść i tak ma limit 0,9 A).
- Wszystkie te liczby w amperach liczy `sim.bench_values` z `data/params.json`.
- Taśma 5050 12 V: ok. 1,2 A/m. Stanowisko: 2×15 cm na wyjście, ok. 10 cm biuro, ok. 31 cm warsztat.
- Zasilacz 1,5 A. Firmware nie pozwala, żeby szacowany prąd trzech wyjść przekroczył 0,9 A. Bez bezpiecznika: zasilacz sam ogranicza prąd, a strażnika mocy robi firmware z drugiego czujnika.

## Piny ESP32-C3-Zero-M (decyzja z 24.11, sprawdzić na płytce przed pierwszym podłączeniem)

Ten sam układ ESP32-C3 co SuperMini, ale z fabrycznie przylutowanymi pinami. Druga płytka to ładowarka z OCPP albo zapas.

| Funkcja | GPIO |
| --- | --- |
| PWM wyjście 1 (autobus 1) | 3 |
| PWM wyjście 2 (autobus 2) | 4 |
| PWM wyjście 3 (autobus 3) | 5 |
| ACS712 A, pomiar sterownika, przez dzielnik 10 kΩ / 10 kΩ (ADC) | 0 |
| ACS712 B, pomiar „po stronie operatora” (strażnik mocy), przez dzielnik 10 kΩ / 10 kΩ (ADC) | 1 |
| Dioda alarmu przez 220 Ω | 6 |
| Wyłącznik główny biura i warsztatu (4. IRLZ44N) | 7 |
| Wbudowana dioda RGB, tylko status | 10 |

Przetwornik ADC jest tylko na GPIO 0–4, dlatego drugi czujnik zajął GPIO 1, a wyłącznik główny przeszedł z GPIO 1 na GPIO 7. Nie używamy GPIO 2, 8 i 9: to piny konfiguracyjne przy starcie (GPIO 9 to przycisk BOOT), a rezystor 10 kΩ do masy na bramce mógłby zablokować uruchomienie. PWM ok. 5 kHz, rozdzielczość 10 bit. Wgrywanie programu: przytrzymać BOOT, podłączyć kabel USB-C, puścić.

## Tor prądu

Zasilacz 12 V → gniazdo DC z zaciskami → ACS712 B (IP+ → IP−) → ACS712 A (IP+ → IP−) → szyna +12 V → wszystkie taśmy LED.

Oba czujniki są w szeregu i mierzą ten sam prąd całej zajezdni, ale niezależnie:

- ACS712 A to pomiar sterownika: firmware wysyła go laptopowi jako `i`, a laptop liczy z niego pobór budynku.
- ACS712 B to pomiar „po stronie operatora”, jak licznik albo strażnik mocy na przyłączu. Czyta go tylko firmware i tylko z niego robi wyłączenie.
- Taśmy trzech stanowisk → dren IRLZ44N sterowanego PWM → źródło → masa.
- Taśmy biura i warsztatu → dren czwartego IRLZ44N (wyłącznik główny, GPIO 7) → masa. Po starcie firmware trzyma wyłącznik główny wyłączony do komendy `{"main": true}`, potem jest stale włączony. Warsztat ma w torze ręczny przełącznik, więc sterownik tego poboru nie kontroluje, tylko widzi go w pomiarze.
- Bramki: GPIO → 220 Ω → bramka, 10 kΩ bramka–masa.
- Oba ACS712 zasilane z pinu 5V płytki. Wyjście każdego idzie przez własny dzielnik 10 kΩ / 10 kΩ (A na GPIO 0, B na GPIO 1), bo ESP32-C3 mierzy tylko do ok. 2,5 V.
- Masa ESP32 wspólna z masą 12 V.
- Bez lutowania: taśmy przez złączki zatrzaskowe, dłuższe odcinki przewodem 2×0,5 mm² przez WAGO.

Gdy prąd z czujnika B przekracza 1,0 A dłużej niż 1 s, firmware wyłącza wszystkie cztery tranzystory i zapala diodę alarmu (stan `tripped`). Wyłączenie robi firmware, a nie laptop, i korzysta z drugiego czujnika, więc nie zależy od łącza USB, od laptopa ani od czujnika A. W scenie awarii czujnika odłączamy przewód OUT czujnika A: sterownik traci pomiar i przechodzi w tryb bezpieczny, a strażnik mocy działa dalej.

## Protokół USB (ESP32 ↔ laptop)

JSON, jedna linia na wiadomość, USB CDC, 115200.

### ESP32 → laptop, 10 razy na sekundę

`{"t":12345,"i":0.98,"ok":true,"duty":[0.78,0.78,0.78],"state":"normal"}`

- `i` prąd przyłącza [A] z czujnika A, średnia z wielu próbek ACS712, więc przy PWM to średni prąd. ACS712 nie mierzy napięcia, więc pola `v` już nie ma.
- `ok` false, gdy odczyt czujnika A jest niewiarygodny. Propozycja do sprawdzenia na stanowisku: średnia poza zakresem od −0,2 A do 1,6 A (zasilacz daje najwyżej 1,5 A). Odłączony przewód OUT czujnika daje ok. −13 A, bo dzielnik ściąga wejście do 0 V; to scena awarii czujnika na filmie.
- `duty` wypełnienie, które firmware naprawdę ustawia (w stanach `fw_fallback` i `tripped` inne niż ostatnia komenda laptopa).
- `state` jeden z pięciu stanów:

| `state` | Kto decyduje | Znaczenie |
| --- | --- | --- |
| `normal` | laptop | pomiar poprawny, sterownik dzieli wolną moc |
| `hold` | laptop | krótka przerwa w odczycie, sterownik liczy z ostatniej wartości |
| `safe` | laptop | tryb bezpieczny z profilu godzinowego, alarm |
| `fw_fallback` | firmware | brak komendy przez 3 s, wyjścia na `safe_duty`, dioda alarmu miga |
| `tripped` | firmware | strażnik mocy zadziałał: cztery tranzystory wyłączone, dioda alarmu świeci ciągle |

`normal`, `hold` i `safe` to stany sterownika na laptopie. Laptop podaje swój stan w komendzie `duty`, a ESP32 go powtarza, żeby log i panel miały jedno źródło stanu (propozycja do potwierdzenia). Stan awaryjny firmware (`fw_fallback`, `tripped`) może nastąpić z każdego stanu laptopa i ma pierwszeństwo: `tripped` przed `fw_fallback`, `fw_fallback` przed stanem laptopa.

### Laptop → ESP32

- `{"duty":[0.78,0.78,0.78],"state":"normal"}`: wypełnienie 0..1 na kanał i stan sterownika (`normal`, `hold` albo `safe`). Co ok. 200 ms. Każda taka komenda zeruje licznik 3 s.
- `{"main":true}` albo `{"main":false}`: wyłącznik główny biura i warsztatu. Tarowanie zera przy starcie wymaga wyłączonego wyłącznika głównego, więc firmware trzyma go wyłączonego, dopóki laptop nie wyśle `{"main":true}`.
- `{"safe_duty":[0.42,0.41,0.43]}`: wypełnienie dla stanu `fw_fallback`, wysyłane przez laptop po kalibracji (liczby to przykład). Firmware nie zna kalibracji kanałów, więc sam nie przeliczy 0,15 A na wypełnienie: laptop liczy `safe_duty_k` = 0,15 A / kalibracja_k. Do czasu tej komendy `fw_fallback` oznacza wyjścia wyłączone.
- `{"reset":true}`: wyjście ze stanu `tripped`. Firmware gasi alarm i wraca do stanu jak po starcie (wszystkie tranzystory wyłączone, bez ponownego tarowania), a laptop włącza wyłącznik główny i znowu wysyła `duty`. W stanie `tripped` firmware ignoruje `duty` i `main`. Jeśli przeciążenie trwa, strażnik mocy zadziała ponownie po 1 s.

### Stany firmware

- Brak komendy `duty` przez 3 s → `fw_fallback`: firmware ustawia `safe_duty` na wszystkich kanałach, czyli (nastawa − biuro − warsztat) / 3 = (38 − 20) / 3 = 6 kW na wyjście, 0,15 A (`sim.bench_values`). Firmware nie zna profilu budynku, więc to podział liczony z najgorszego przypadku. Dioda alarmu miga (`stanowisko.miganie_diody_hz`, 1 Hz), bo bez laptopa to jedyny sygnał awarii; miganie odróżnia ten stan od `tripped`, w którym dioda świeci ciągle (decyzja z 25.11). Pierwsza poprawna komenda `duty` kończy ten stan i gasi diodę.
- Prąd z czujnika B powyżej 1,0 A dłużej niż 1 s → `tripped`, z każdego stanu, także z `fw_fallback`. Wyjście tylko przez `{"reset":true}`.

### Kolejność przy starcie

1. Firmware: wszystkie cztery tranzystory wyłączone, tarowanie zera obu czujników.
2. Laptop: kalibracja kanałów (wypełnienie 1,0 po kolei, wyłącznik główny wyłączony), potem `{"safe_duty":[...]}`.
3. Laptop: `{"main":true}`, potem zwykła pętla z `duty`.

## Algorytm sterownika (laptop)

1. Odczyt `i` z ESP32. Krótką przerwę w odczycie (`ok` = false) przetrzymujemy na ostatniej wartości (stan `hold`). Czas przetrzymania ma dwie wartości w `data/params.json`:
   - `przetrzymanie_odczytu_stanowisko_s` = 2 s na stanowisku. Musi być krótszy niż 3 s z kryterium „tryb bezpieczny w ciągu 3 s”, inaczej scena awarii czujnika trwałaby minutę.
   - `przetrzymanie_odczytu_s` = 60 s w prawdziwej zajezdni, gdzie krótkie przerwy w odczycie licznika nie powinny za każdym razem ograniczać ładowania. Skok w budynku w tym czasie to najwyżej minuta przekroczenia mocy umownej, a nie wyłączenie. Wartość do potwierdzenia przy wdrożeniu.

   Dłuższa awaria: tryb bezpieczny (stan `safe`) z profilu godzinowego, budynek = najwyższy pobór o tej godzinie z ostatnich 7 dni + 3 kW; bez historii najgorszy przypadek (20 kW). W trybie bezpiecznym zawsze alarm. Funkcja: `sim.safe_building_kw`.
   Na stanowisku laptop wczytuje profil z pliku `data/profil_budynku.json` (24 wartości na godziny zegara, bez marginesu, generuje `python sim/demo.py`), bo przed nagraniem nie zbierzemy 7 dni historii (decyzja z 25.11). Godzina profilu to zegar sceny, który laptop prowadzi od przyjazdu autobusów (19:00).
2. Pobór budynku = `i` − Σ(kalibracja_k × duty_k). Kalibracja: prąd kanału przy duty 1,0, mierzony raz na starcie. W prawdziwej zajezdni ten pomiar zapisujemy co godzinę do profilu (maksimum z 7 dni).
3. Wolna moc = nastawa (38 kW = 0,95 A) − budynek.
4. Podział: `sim.allocate(...)` w jednostkach stanowiska. Równo między pojazdy, które jeszcze potrzebują energii; moc, której pojazd nie może przyjąć, wraca do pozostałych. Służy do tego ostatni argument `can_take_kw` (ile każdy pojazd może teraz przyjąć): w symulacji to energia brakująca do pełna, w prawdziwej zajezdni moc, którą ładowarka zgłasza w MeterValues, gdy pojazd bierze mniej, niż mu wolno. Na stanowisku zostaje pusty, bo taśma LED bierze tyle, ile dostanie.
5. duty_k = prąd_k / kalibracja_k, obcięte do 0..1 i do limitu sumy 0,9 A.
6. Log CSV: czas, i, budynek, duty, tryb, stan. Z niego wykres model kontra pomiar.

Punkty odniesienia bez pomiaru liczy jedna funkcja rdzenia, `sim.fixed_split_kw`: `s10`, `s67` i `zegar` (harmonogram na zegarze: w zwykłych godzinach warsztatu 3×6,67 kW, poza nimi 3×11,67 kW). `zegar` remisuje ze sterownikiem, dopóki budynek trzyma się zegara, a przy warsztacie o innej porze daje 55 kW przez 2 h (scenariusz `warsztat_o_innej_porze`); czy pokazujemy go też na stanowisku i na filmie, jest do decyzji. Tryby do porównania na filmie: `s67` (bezpieczny stały podział na najgorszy przypadek, 0/3 i 73% energii) kontra `ctl` (sterownik, 3/3 i 100%) to główne porównanie; `s10` (stały 3×10 kW) pokazuje przekroczenie: na stanowisku strażnik mocy wyłącza, gdy prąd przekracza 1,0 A dłużej niż 1 s, a w symulacji to 2 h na 125% mocy umownej. Warianty trybu bezpiecznego (`najgorszy`, `ostatni_pomiar`, `profil`) porównuje tabela `tryb_bezpieczny` w `data/expected_results.json`.

## Symulacja: dwie osie czasu

- Czas okna ładowania `t_h`: godziny postoju liczone od przyjazdu, najpierw noc, zaraz po niej przerwa w południe. Tak liczy `simulate`, tak są zapisane scenariusze w `data/params.json` (`warsztat_od_h`, `awaria_od_h`, `historia_warsztatu_h`) i pole `t_h` w `data/demo/`.
- Godzina zegara 0–24: sekcja `tydzien`, bilans tygodniowy (`simulate_week`), wejście planera, pole `godzina` w harmonogramie i w `data/demo/`.
- Przeliczenie jest w jednym miejscu: `sim.workshop_window_h` (godziny warsztatu z zegara na czas okna, tylko część wspólna z postojem) i `sim.window_time`. Dzięki temu warsztat podany w planerze o dowolnej godzinie, także przez północ albo w czasie kursów, trafia w te same godziny w harmonogramie doby, w trzech ścieżkach i w bilansie tygodnia.

## Pliki generowane

`data/expected_results.json` (`python sim/gridlight_sim.py --json > data/expected_results.json`), `data/demo/*.json` i `data/profil_budynku.json` (`python sim/demo.py`), `data/plan_referencyjny.json` (`python sim/planer.py --json > data/plan_referencyjny.json`; wyniki planera dla strony projektu: zajezdnia referencyjna i ten sam plan dla przebiegów z ankiet). Nie edytujemy ich ręcznie; testy sprawdzają, że zgadzają się z rdzeniem. Każdy ma w polu `_opis`, czym go odtworzyć.

## Kryteria „gotowe”

- `pytest -q` przechodzi: symulacja daje liczby z `data/expected_results.json`.
- Na stanowisku pobór trzyma limit; po włączeniu warsztatu wraca pod limit w mniej niż 1 s.
- Odłączony czujnik albo laptop: tryb bezpieczny w ciągu 3 s (przetrzymanie odczytu na stanowisku 2 s).
- Odłączony czujnik A nie wyłącza strażnika mocy: przekroczenie 1,0 A dłużej niż 1 s nadal kończy się stanem `tripped`.
- Z logu da się zrobić wykres model kontra pomiar z jedną liczbą błędu.
- Planer liczy trzy przypadki: zajezdnia autobusowa, przewoźnik, zajezdnia poza Europą (`data/params.json`, sekcja `przypadki`; wyniki w `data/expected_results.json`, klucz `przypadki`).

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
