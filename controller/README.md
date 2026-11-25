# Sterownik (laptop)

Do zrobienia (Python 3, pyserial):

- połączenie z ESP32 po USB, odczyt JSON, wysyłanie `{"duty":[...],"state":"..."}` co ok. 200 ms;
- kalibracja kanałów na starcie (duty 1,0 po kolei, wyłącznik główny wyłączony), potem `{"safe_duty":[...]}` i `{"main":true}`;
- stany `normal`, `hold` (przetrzymanie odczytu, na stanowisku 2 s) i `safe`; w stanie `safe` profil budynku z pliku `data/profil_budynku.json` + margines, godzina z zegara sceny; po stanie `tripped` komenda `{"reset":true}`;
- algorytm z `docs/architektura.md`, podział przez `sim/gridlight_sim.allocate`;
- tryby `ctl`, `s10`, `s67` do porównania na filmie;
- log CSV i panel na żywo (strona z wykresem, otwierana z telefonu przez kod QR).

Do czasu dostawy części: tryb symulowanego stanowiska (te same wiadomości JSON, prąd liczony z modelu taśm i budynku).

## Tryb demo panelu

Zanim stanowisko będzie gotowe, panel może odtwarzać przebiegi z `data/demo/`. To pliki generowane: nie edytuj ich ręcznie, odtwarza je `python sim/demo.py`, a test pilnuje zgodności z rdzeniem. Zwykły JSON, jeden krok symulacji w jednej linii:

| Plik | Scenariusz |
| --- | --- |
| `zwykla_noc.json` | zwykła doba, 19:00–06:00 i 11:00–14:00 |
| `warsztat.json` | warsztat +15 kW 19:00–21:00 |
| `awaria_czujnika.json` | warsztat jak zwykle, czujnik psuje się o 22:00 → tryb bezpieczny z profilu, alarm |

Każdy plik: `limit_kw`, `nastawa_kw`, `prog_wylaczenia_kw`, `krok_h`, `skala_kw_na_amper` i `tryby` → `ctl` (sterownik), `s67` (bezpieczny stały podział), `s10` (stały 3×10 kW). Każdy tryb ma `wynik` (gotowe autobusy i procent dostarczonej energii, przekroczenie, wyłączenie) i `kroki`, krok co 15 min:

`{"t_h": 3.0, "godzina": "22:00", "stan": "safe", "alarm": true, "budynek_kw": 5.0, "budynek_przyjety_kw": 8.0, "obecne": [true, true, true], "moc_kw": [10.0, 10.0, 10.0], "energia_kwh": [23.0, 23.0, 23.0], "pobor_kw": 35.0, "pobor_a": 0.875, "przekroczenie": false, "wylaczenie": false}`

`stan` ma te same wartości co protokół USB (`normal`, `safe`, `tripped`; null w trybach bez sterownika), więc panel może mieć jeden kod dla demo i dla stanowiska. Po nocy `godzina` przeskakuje do przerwy w południe.
