# Sterownik (laptop)

Do zrobienia (Python 3, pyserial):

- połączenie z ESP32 po USB, odczyt JSON, wysyłanie `{"duty":[...],"state":"..."}` co ok. 200 ms;
- kalibracja kanałów na starcie (duty 1,0 po kolei, wyłącznik główny wyłączony), potem `{"safe_duty":[...]}` i `{"main":true}`;
- stany `normal`, `hold` (przetrzymanie odczytu, na stanowisku 2 s) i `safe`; po stanie `tripped` komenda `{"reset":true}`;
- algorytm z `docs/architektura.md`, podział przez `sim/gridlight_sim.allocate`;
- tryby `ctl`, `s10`, `s67` do porównania na filmie;
- log CSV i panel na żywo (strona z wykresem, otwierana z telefonu przez kod QR).

Do czasu dostawy części: tryb symulowanego stanowiska (te same wiadomości JSON, prąd liczony z modelu taśm i budynku).
