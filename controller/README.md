# Controller (laptop)

| File | What it is |
| --- | --- |
| `sterownik.py` | the controller: start-up calibration, control loop every 200 ms, modes `ctl` / `s67` / `s10` / `zegar`, screen, keys, CSV log |
| `symulator.py` | simulated bench: pretends to be the ESP32 with the same JSON protocol and state machine as `firmware/gridlight/gridlight.ino` |
| `wykres.py` | measured vs model plot (SVG) from a CSV log, with one error number |
| `test_sterownik.py` | tests of every bench "done" criterion from `docs/architektura.md` on the simulator |

Contract: `docs/architektura.md` ("Protokół USB", "Kolejność przy starcie", "Algorytm sterownika"). The controller has no power-sharing logic of its own: `ctl` calls `sim.allocate`, the reference modes call `sim.fixed_split_kw`. All numbers come from `data/params.json` (through `sim.bench_values`) and `data/profil_budynku.json`.

## Install

Python 3.9 or newer. The simulator, the tests and the plot need nothing but the standard library and `pytest`. The real ESP32 needs `pyserial`:

```bash
python3 -m pip install pyserial pytest
```

## Run

With the simulated bench (no board):

```bash
python3 controller/sterownik.py --sym
```

With the ESP32 (find the port with `ls /dev/cu.usbmodem*`):

```bash
python3 controller/sterownik.py --port /dev/cu.usbmodem1101
```

Useful options:

| Option | Meaning |
| --- | --- |
| `--tryb ctl\|s67\|s10\|zegar` | start mode (default `ctl`) |
| `--przyspieszenie 60` | scene clock speed, scene seconds per real second (default 60: 1 minute = 1 hour) |
| `--warsztat` | ESP32: the workshop switch is on at start (marker for the model in the log; `w` toggles it later) |
| `--zegar-start 22` | scene clock at start (default 19:00, bus arrival `tydzien.przyjazd_h`) |
| `--kalibracja logs/kalibracja.json` | reuse the last calibration instead of measuring again |
| `--log file.csv` | log path (default `logs/sterownik_<date>_<time>.csv`) |
| `--czas 120` | stop after 120 s |
| `--zdarzenia 10:warsztat,25:warsztat,40:czujnik_a` | simulator only: scripted scene events, seconds from start (`warsztat`, `czujnik_a`, `laptop`; each toggles) |
| `--szum-a 0.01` | simulator only: sensor noise, standard deviation in A |
| `--wirtualny` | simulator only, with `--czas`: run in virtual time as fast as possible, no screen |
| `--bez-ekranu` | no full-screen display and no keys |

On quit (`q` or Ctrl+C) the controller sends duty 0 and main switch off. A calibration measured on the real ESP32 is saved to `logs/kalibracja.json`; a simulator calibration is never saved.

## Keys

| Key | Action |
| --- | --- |
| `1` `2` `3` `4` | mode `ctl` (controller), `s67` (fixed worst-case split), `s10` (fixed 3 × 10 kW), `zegar` (clock schedule) |
| `w` | workshop on/off. Simulator: switches the simulated workshop. ESP32: flip the real switch at the same moment; the key only marks it for the model in the log |
| `a` | simulator: unplug / plug the sensor A OUT wire. ESP32: unplug the wire by hand |
| `m` | mute the laptop: no more `duty` commands, after 3 s the ESP32 goes to `fw_fallback`; press again to resume |
| `r` | reset after `tripped` (never automatic). Sends `{"reset":true}` then `{"main":true}` |
| `t` | restart the scene clock at the start hour |
| `+` / `-` | scene clock twice as fast / half as fast |
| `q` | quit |

The screen shows the scene clock, mode, controller state and ESP32 state, `i`, measured and assumed building draw, model draw, duty and current of each output, the calibration and the last events. Banners for `tripped`, `fw_fallback` and safe mode.

## What the controller does

1. **Start** ("Kolejność przy starcie"): waits for ESP32 data (if the ESP32 is `tripped`, waits for `r`), sends `{"main":false}`, calibrates: all outputs off, then each channel at duty 1.0 in turn (0.6 s settle, 1 s mean). `calibration_k` = channel current minus the all-off current. Then `{"safe_duty":[...]}` with `0.15 A / calibration_k` (`sim.bench_values()["bez_laptopa_a_na_wyjscie"]`), then `{"main":true}`, and the scene clock starts.
2. **Loop every 200 ms**, mode `ctl`:
   - state `normal`: the latest message has `ok` = true. Building = `i` − Σ(calibration_k × duty_k), using the duty the ESP32 reports. Only reports whose duty is the same as in the previous report are used, so the whole 100 ms window had that duty. After start and after a reset, until the first such reading, the building is the worst case (office + workshop).
   - state `hold`: no valid reading for up to `sterownik.przetrzymanie_odczytu_stanowisko_s` (2 s): last measured building, skipping the very last valid report. When the sensor A wire is pulled in the last few ms of a 100 ms window, the mean still looks valid but is far too low (0.97 × 0.95 A + 0.03 × (−13.5 A) = 0.52 A); holding that value for 2 s would overload the bench and trip the guard.
   - state `safe`: longer than that: building = hourly profile from `data/profil_budynku.json` at the scene clock hour + `margines_bezpieczny_kw` (no history: worst case). In the charging hours these are exactly the numbers of `sim.safe_building_kw("profil", ...)` (tested).
   - free power and split: `sim.allocate(setpoint 0.95 A, building, all three outputs, max per output 0.75 A)` in bench amperes, `can_take_kw` empty.
   - duty_k = current_k / calibration_k, clipped to 0..1, then scaled down together if the sum of the three outputs would exceed `stanowisko.maks_suma_wyjsc_a` (0.9 A).
3. Modes `s67`, `s10`, `zegar`: `sim.fixed_split_kw` per output in amperes, no measurement (state sent as `normal`), same clipping.

## CSV log

One row per loop (200 ms):

`czas_s, zegar_sceny, tryb, stan, stan_sterownika, ok, i_a, budynek_a, budynek_przyjety_a, duty_1..3, prad_1..3_a, warsztat, glowny, model_a, wyciszony, zdarzenie`

`stan` is the ESP32 state, `stan_sterownika` the controller's. `prad_k_a` = calibration_k × reported duty_k. `model_a` is what the bench model predicts: office (+ workshop when marked on) from `data/params.json` while the main switch is on, plus Σ `prad_k_a`. `zdarzenie` has key presses and state changes.

## Measured vs model

```bash
python3 controller/wykres.py logs/sterownik_20261209_101500.csv
```

Writes an SVG next to the log and prints the mean absolute error between `i_a` and `model_a` in A and in kW at depot scale (rows with `ok` = 0 are left out). States `hold`, `safe`, `fw_fallback`, `tripped` are shaded.

## Tests

```bash
cd controller && python3 -m pytest -q
```

On the simulator, in virtual time: workshop on → back under the limit in less than 1 s; sensor A unplugged → `safe` in less than 3 s and the guard still trips on overload; laptop silent 3 s → `fw_fallback` with `safe_duty`; `s10` with the workshop trips and `ctl` does not; duty from the loop equals `sim.allocate` / calibration; start-up order; reset only on the operator key; firmware constants and pins against `data/params.json` and `docs/architektura.md`. With `pyserial` installed, one more test runs the real serial code path against `symulator.py --pty` (a pseudo-terminal), in about 9 s.

Serial path without a board:

```bash
python3 controller/symulator.py --pty
```

It prints a port path; run `python3 controller/sterownik.py --port <that path>` in another terminal. Keys in the simulator window: `w` workshop, `a` sensor A, `l` laptop silent (commands dropped), `q` quit.

## Live panel demo mode

Before the bench is ready, the live panel can replay runs from `data/demo/`. These are generated files: do not edit them by hand, `python sim/demo.py` regenerates them and a test checks they match the core. Plain JSON, one simulation step per line:

| File | Scenario |
| --- | --- |
| `zwykla_noc.json` | ordinary day, 19:00 to 06:00 and 11:00 to 14:00 |
| `warsztat.json` | workshop +15 kW 19:00 to 21:00 |
| `awaria_czujnika.json` | workshop as usual, sensor fails at 22:00 → safe mode from the profile, alarm |

Each file: `limit_kw`, `nastawa_kw`, `prog_wylaczenia_kw`, `krok_h`, `skala_kw_na_amper` and `tryby` → `ctl` (controller), `s67` (safe fixed split), `s10` (fixed 3 × 10 kW). Each mode has `wynik` (ready buses and percent of energy delivered, exceedance, trip) and `kroki`, one step every 15 min:

`{"t_h": 3.0, "godzina": "22:00", "stan": "safe", "alarm": true, "budynek_kw": 5.0, "budynek_przyjety_kw": 8.0, "obecne": [true, true, true], "moc_kw": [10.0, 10.0, 10.0], "energia_kwh": [23.0, 23.0, 23.0], "pobor_kw": 35.0, "pobor_a": 0.875, "przekroczenie": false, "wylaczenie": false}`

`stan` has the same values as the USB protocol (`normal`, `safe`, `tripped`; null in modes without the controller), so the panel can use one code path for demo and bench. After the night, `godzina` jumps to the midday break.

The live panel itself (web page with QR code) is not built yet.
