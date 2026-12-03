# Firmware (ESP32-C3-Zero-M)

Do zrobienia (Arduino, płytka „ESP32C3 Dev Module”, USB CDC On Boot: Enabled):

- odczyt dwóch ACS712 (ADC tylko na GPIO 0–4, zakres do ok. 2,5 V), średnia z wielu próbek:
  - czujnik A na GPIO 0: pomiar sterownika, wysyłany laptopowi jako `i` 10 razy na sekundę;
  - czujnik B na GPIO 1: niezależny pomiar „po stronie operatora”, tylko dla strażnika mocy w firmware;
- PWM LEDC na GPIO 3, 4, 5, ok. 5 kHz, 10 bit;
- wyłącznik główny biura i warsztatu (4. IRLZ44N) na GPIO 7, po starcie wyłączony do komendy `{"main":true}`; dioda alarmu na GPIO 6; wbudowana dioda RGB na GPIO 10 tylko jako status;
- protokół JSON po USB zgodnie z `docs/architektura.md`: pole `state` (`normal`, `hold`, `safe`, `fw_fallback`, `tripped`) i komendy `duty`, `main`, `safe_duty`, `reset`;
- watchdog: 3 s bez komendy `duty` → stan `fw_fallback`, wyjścia na `safe_duty`. Wartość przysyła laptop po kalibracji (6 kW na wyjście, czyli 0,15 A z `sim.bench_values`, przeliczone na wypełnienie); firmware nie zna kalibracji, więc do czasu tej komendy wyłącza wyjścia; w `fw_fallback` dioda alarmu miga (1 Hz, `stanowisko.miganie_diody_hz`);
- limit sumy trzech wyjść 0,9 A (szacunek z kalibracji);
- strażnik mocy: prąd z czujnika B powyżej 1,0 A dłużej niż 1 s → stan `tripped`, wszystkie cztery tranzystory wyłączone i dioda alarmu świeci ciągle. Działa z każdego stanu, bez laptopa i bez czujnika A. Wyjście tylko komendą `{"reset":true}`. To model strażnika mocy ustawionego na moc umowną, a nie bezpiecznika.

Wgrywanie: przytrzymać BOOT, podłączyć kabel USB-C, puścić. Piny sprawdzić na płytce przed pierwszym podłączeniem.

## Pomiar ACS712

- Czujnik daje 185 mV/A wokół połowy napięcia zasilania. Po dzielniku 10 kΩ / 10 kΩ to ok. 92 mV/A wokół ok. 1,25 V.
- Zapas nastawy to 0,05 A (2 kW między 0,95 A a 1,0 A), czyli ok. 4,6 mV na wejściu ADC. To mało przy szumie czujnika i przetwornika, dlatego:
  - uśredniamy wiele próbek na każdy wynik;
  - zero obu czujników tarujemy przy każdym starcie, przy wyłączonych wyjściach i wyłączniku głównym (czujnik jest ratiometryczny, a 5 V z USB się waha);
  - skalę obu czujników kalibrujemy multimetrem w trzech punktach (0, ok. 0,5 A, ok. 1,0 A).
- Rozrzut odczytu mierzymy na stanowisku przed nagraniem. Jeśli jest porównywalny z 0,05 A, trzeba to wiedzieć przed sceną z warsztatem.
- Odłączony przewód OUT czujnika A: dzielnik ściąga wejście do 0 V, odczyt ok. −13 A, więc `ok` = false i sterownik przechodzi w tryb bezpieczny. Czujnik B mierzy dalej, więc strażnik mocy działa także w tej scenie.
- Przy PWM ok. 5 kHz średnia z próbek z wielu okresów daje średni prąd taśm.

## Konsola testowa stanowiska

`firmware/test_stanowiska/test_stanowiska.ino` uruchamia sprzęt krok po kroku, zanim powstanie docelowy firmware: odczyt obu ACS712 (z tarowaniem zera), trzy kanały PWM, wyłącznik główny, dioda alarmu, kalibracja kanałów (komenda `k`) i strażnik mocy z czujnika B (1,0 A dłużej niż 1 s → `TRIPPED`, wyjście komendą `r`). Komendy wpisuje się w Monitorze portu (115200, „New Line”), lista po wpisaniu `?`. Nie ma protokołu JSON ani stanu `fw_fallback`. Liczby skopiowane z `data/params.json` (sekcja `stanowisko`) są opisane w nagłówku pliku.
