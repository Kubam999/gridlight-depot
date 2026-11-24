# Firmware (ESP32-C3-Zero-M)

Do zrobienia (Arduino, płytka „ESP32C3 Dev Module”, USB CDC On Boot: Enabled):

- odczyt ACS712 na GPIO 0 (ADC, zakres do ok. 2,5 V), średnia z wielu próbek, wynik 10 razy na sekundę;
- PWM LEDC na GPIO 3, 4, 5, ok. 5 kHz, 10 bit;
- wyłącznik główny biura i warsztatu (4. IRLZ44N) na GPIO 1, normalnie włączony; dioda alarmu na GPIO 6; wbudowana dioda RGB na GPIO 10 tylko jako status;
- protokół JSON po USB zgodnie z `docs/architektura.md`;
- watchdog: 3 s bez komendy → `SAFE_DUTY` na wszystkich kanałach, 6 kW na wyjście, czyli 0,15 A (`sim.bench_values`);
- limit sumy trzech wyjść 0,9 A (szacunek z kalibracji);
- wyłączenie „przyłącza”: pobór powyżej 1,0 A dłużej niż 1 s → wszystkie cztery tranzystory wyłączone i dioda alarmu (propozycja: w firmware, żeby nie zależało od laptopa).

Wgrywanie: przytrzymać BOOT, podłączyć kabel USB-C, puścić. Piny sprawdzić na płytce przed pierwszym podłączeniem.

## Pomiar ACS712

- Czujnik daje 185 mV/A wokół połowy napięcia zasilania. Po dzielniku 10 kΩ / 10 kΩ to ok. 92 mV/A wokół ok. 1,25 V.
- Zapas nastawy to 0,05 A (2 kW między 0,95 A a 1,0 A), czyli ok. 4,6 mV na wejściu ADC. To mało przy szumie czujnika i przetwornika, dlatego:
  - uśredniamy wiele próbek na każdy wynik;
  - zero tarujemy przy każdym starcie, przy wyłączonych wyjściach i wyłączniku głównym (czujnik jest ratiometryczny, a 5 V z USB się waha);
  - skalę kalibrujemy multimetrem w trzech punktach (0, ok. 0,5 A, ok. 1,0 A).
- Rozrzut odczytu mierzymy na stanowisku przed nagraniem. Jeśli jest porównywalny z 0,05 A, trzeba to wiedzieć przed sceną z warsztatem.
- Odłączony przewód OUT: dzielnik ściąga wejście do 0 V, odczyt ok. −13 A, więc `ok` = false i sterownik przechodzi w tryb bezpieczny.
- Przy PWM ok. 5 kHz średnia z próbek z wielu okresów daje średni prąd taśm.
