# GridLight Depot

A low-cost, open kit that lets small bus and truck depots go electric on the grid connection they already have.

Entry for the WFEO Hackathon 2027, Challenge 2: Clean Mobility and Energy Transition (SDG 7).

## Repository map

| Path | What it is | State |
| --- | --- | --- |
| `data/params.json` | every number in the project: reference depot, scenarios, controller settings, three planner cases, cost rates | source of truth, edit here |
| `sim/gridlight_sim.py` | the core: the one power-sharing function (`allocate`), the charging-window simulation (`simulate`), safe mode, weekly battery balance, three paths | working, tested |
| `sim/planer.py` | planner entry point: one input dictionary in, everything the web app shows out (`plan`) | working, tested |
| `sim/demo.py` | writes the step-by-step runs for the live panel's demo mode and the building profile for the bench | working, tested |
| `sim/eksplorator.py` | precomputes the planner for the "Try your depot" section of the project page (buses, distance, connection) | working, tested |
| `sim/sensitivity.py` | which assumption moves the result most | working, tested |
| `sim/test_sim.py`, `sim/test_planer.py`, `sim/test_site.py` | tests of the core, of the planner and demo data, and of the project page | `pytest -q` in `sim/` |
| `data/expected_results.json`, `data/demo/`, `data/profil_budynku.json`, `data/plan_referencyjny.json`, `data/eksplorator.json` | generated files, see below | do not edit by hand |
| `site/` | project page: all text in `index.html`, all numbers filled in from the data files (`site/README.md`) | live on GitHub Pages, dark and light theme |
| `planner/README.md` | planner input and output format (the contract for the web app) | format fixed, app to build |
| `controller/` | laptop controller for the 12 V bench (`sterownik.py`), simulated bench (`symulator.py`), measured vs model plot (`wykres.py`); see `controller/README.md`, also for the live panel demo data format | controller working on the simulator, tested; live panel to build |
| `firmware/` | ESP32-C3 firmware (`gridlight/gridlight.ino`) and bench test console; see `firmware/README.md` | written, not yet run on the board |
| `docs/architektura.md` | contract between the parts: modules, pins, USB protocol, controller algorithm, done criteria | read first |

Documentation is in Polish; the interface and this README are in English.

## Where to start

1. `docs/architektura.md`: how the parts fit together.
2. `data/params.json`: the numbers. The code in `sim/` reads them from here instead of hard-coding them; a number we do not have yet stays a parameter marked “do potwierdzenia” (to confirm).
3. `sim/gridlight_sim.py`: `allocate` and `simulate`. The planner and the controller call this logic and never keep their own copy (a JavaScript copy is allowed only if it reproduces `data/expected_results.json`).
4. Building the web app: `planner/README.md` (planner) and `controller/README.md` (live panel demo data).

## Run

Python 3.9 or newer (checked on 3.9 and 3.14), no dependencies besides `pytest` for the tests (`pip install pytest`).

```bash
cd sim
pytest -q                        # all tests, under 2 s
python gridlight_sim.py          # scenario, threshold, safe-mode, weekly and three-path tables
python sensitivity.py            # which assumption moves the result most
python planer.py                 # planner results for the three cases (JSON)
python planer.py my_depot.json   # planner results for your own depot (input format in planner/README.md)
```

Bench controller on the simulated bench, and its tests (details in `controller/README.md`):

```bash
python3 controller/sterownik.py --sym
cd controller && python3 -m pytest -q
```

Project page: run `python3 -m http.server` in the repository root and open `http://localhost:8000/site/`.

## Generated files

Five kinds of files are written by scripts and checked by the tests. After a deliberate change in `data/params.json` or in the core, regenerate them from the repository root and commit them together with the change:

| File | Regenerate with | Test that fails when it is stale |
| --- | --- | --- |
| `data/expected_results.json` | `python sim/gridlight_sim.py --json > data/expected_results.json` | `test_table_matches_expected`, `test_other_tables_match_expected`, `test_cases_match_expected` |
| `data/demo/*.json` | `python sim/demo.py` | `test_demo_files_match_core` |
| `data/profil_budynku.json` | `python sim/demo.py` | `test_profile_file_for_the_bench` |
| `data/plan_referencyjny.json` | `python sim/planer.py --json > data/plan_referencyjny.json` | `test_reference_plan_file_matches_planner` |
| `data/eksplorator.json` | `python sim/eksplorator.py > data/eksplorator.json` | `test_cells_match_the_planner`, `test_axes_follow_params` |

They are plain JSON with one result or one simulation step per line, so a diff shows exactly which numbers moved.

## Reference depot

Three school buses, 100 km a day each, a 40 kW contracted connection (58 A per phase behind a 63 A main protection) with a 5 kW building load, three 30 kW DC chargers and a workshop that adds 15 kW for two hours when the buses come back. The controller holds the whole depot at a 38 kW setpoint, 2 kW below the limit. Daily need is about 383 kWh (127.8 kWh per bus); 33 kW over a 14-hour stay (night plus midday break) gives 462 kWh, and the workshop's two evening hours take 30 kWh of that, which leaves a margin of 49 kWh (13%).

### Charger

The charger chosen for the project is the Alfen DC Charger 30 kW: one CCS2 connector, 30 kW DC output, OCPP 1.6J ([datasheet](https://info.alfen.com/hubfs/Alfen%20DC%20Charger%2030%20kW-datasheet.pdf)). The controller needs OCPP smart charging (`SetChargingProfile` with a `TxDefaultProfile`), which the datasheet does not state explicitly, so it is a condition of purchase to confirm with the manufacturer. Fallback: Sungrow IDC30E (30 kW, CCS2, OCPP 1.6J, load management in the [datasheet](https://info-support.sungrowpower.com/application/pdf/2025/08/04/DS_20250722_IDC30E_Datasheet_V2_EN.pdf)). The charger power is defined once, in `data/params.json` (`zajezdnia.maks_na_wyjscie_kw`), and every calculation in `sim/` reads it from there.

### With and without the controller

A depot can also charge without a controller. The table compares three ways of doing that with the controller, all computed by the same simulation:

- **Safe fixed split, 3×6.7 kW.** Sized for the worst-case building load, so it can never exceed the contracted power. It never gets a single bus ready.
- **Timer schedule, no measurement.** A fixed split by the clock: 3×6.7 kW during the workshop's usual hours (19:00–21:00) and 3×11.7 kW for the rest of the stay. It loads the connection to exactly 40 kW and has no margin.
- **Fixed 3×10 kW.** Ignores the building.

The controller measures the connection, so it uses the power the building actually leaves free. It splits that power equally between the vehicles that still need energy, and whatever one vehicle cannot take (a nearly full battery, the charger's own limit) goes to the others.

| Scenario | Safe fixed split, 3×6.7 kW | Timer schedule, no measurement | GridLight controller | Fixed 3×10 kW |
| --- | --- | --- | --- | --- |
| Normal day (14 h) | 0/3, 73% | 3/3, 100% | 3/3, 100% | 3/3, 100% |
| Night only (11 h) | 0/3, 57% | 0/3, 93% | 0/3, 95% (20 kWh short) | 0/3, 86% |
| Workshop at its usual hours, +15 kW for 2 h | 0/3, 73% | 3/3, 100% | 3/3, 100% | 3/3, 100%, but 2 h at 125% of contracted power |
| Workshop at an unusual hour (23:00–01:00) | 0/3, 73% | 3/3, 100%, but 2 h at 137.5% of contracted power | 3/3, 100% | 3/3, 100%, but 2 h at 125% of contracted power |
| Bus 3 returns 3 h late | 0/3, 68% | 3/3, 100% | 3/3, 100% | 2/3, 95% |
| Current sensor fails (hourly-profile safe mode) | 0/3, 73% | 3/3, 100% | 3/3, 100% | 3/3, 100% |

Each cell gives the buses ready for departure and the share of the needed energy that all three received. Simulation step 15 minutes.

What the table says, without flattering the controller: as long as the building follows the clock, a well-set timer schedule does as well as the controller, and it needs no measurement. The controller earns its place on the day the building does not follow the clock. When the workshop starts at 23:00 instead of 19:00, the timer schedule knows nothing about it and takes the depot to 55 kW for two hours, further over the limit than the plain 3×10 kW split, while the controller stays at 38 kW and still gets all three buses ready. The safe fixed split stays within the limit on that day too, but at the price of never getting a bus fully charged.

“Ready” means the bus got back all the energy it used the day before (127.8 kWh from the grid). At a 38 kW setpoint the night alone returns 95% of that, so the table shows 0/3, and under an hour of charging at the midday break closes the gap. A bus at 95% is not a bus that stays in the depot: the weekly balance below shows that with night charging only, at average consumption, the week closes with 175 kWh of usable battery, less than the smallest real battery (208 kWh).

### Exceeding contracted power is not a trip

With a fixed 3×10 kW split the workshop spike takes the depot to 50 kW. That is 72 A on a 63 A protection, 1.15 times its rated current, and it does not have to trip: a circuit breaker holds 1.13 times its rated current for at least an hour, and a gG fuse operates reliably only from 1.6 times. So the simulation separates two events:

- exceeding contracted power (above 40 kW): charging goes on, and we count the time and energy above the limit, here 2 h and 20 kWh;
- a trip (above 1.45 × 63 A, about 63 kW): charging stops for the rest of the stay.

The timer schedule with the workshop at an unusual hour draws 55 kW (79 A, 1.26 times the rated current), which is also an exceedance and not a trip: 2 h and 30 kWh above the limit.

Three chargers running uncontrolled at 30 kW each plus the building draw 95 kW (137 A), or 110 kW while the workshop runs, and do trip the connection. Without a controller, chargers up to 19.4 kW each would only exceed the contracted power with the office alone, and up to 14.4 kW while the workshop runs; anything above trips. So with the chargers a depot would really buy, a depot without control does not just exceed its contracted power, it loses the connection. The protection type and rating are assumptions to confirm with the operator.

### Safe mode when the current sensor fails

Sensor down for the whole 14-hour window, 38 kW setpoint.

| Variant | Quiet building | Workshop at its usual hours | Workshop at unusual hours |
| --- | --- | --- | --- |
| Fixed 3×10 kW, no measurement | 3/3, 100% | 3/3, 100%, 2 h at 125% | 3/3, 100%, 2 h at 125% |
| Worst-case building (20 kW) | 0/3, 66% (131 kWh short) | 0/3, 66%, within the limit | 0/3, 66%, within the limit |
| Last reading + 3 kW for 30 min | 0/3, 67% (125 kWh short) | 0/3, 67%, 30 min at 125% | 0/3, 67%, within the limit |
| Hourly profile: 7-day maximum + 3 kW (chosen) | 3/3, 100% | 3/3, 100% | 3/3, 100%, 2 h at 125% |

“At 125%” means the depot draws 50 kW against 40 kW of contracted power. Each cell gives the buses ready and the share of the needed energy delivered. Without a measurement no variant guarantees both 3/3 and staying within contracted power. The hourly profile covers a typical day and exceeds the limit only when the building behaves unlike the past week, so safe mode always raises an alarm, and a real depot adds a second, independent meter. The test bench has one: a second current sensor on the operator's side of the connection.

### Winter: weekly battery balance

The 38 kW setpoint puts about 139 kWh into each battery over the night and the midday break, or 130 kWh on a working day, because the workshop takes 15 kW from 19:00 to 21:00. In a typical winter week (1.5 kWh/km, an assumption to confirm) a bus uses 150 kWh a day; in a week of extreme frost (1.7 kWh/km, the maximum Solaris gives for very cold days) it uses 170 kWh. The deficit builds up from Monday to Friday and the weekend refills it. Usable battery each bus needs, with the workshop on working days:

| Midday break at the depot | Average (1.15 kWh/km) | Typical winter (1.5 kWh/km) | Extreme frost (1.7 kWh/km) |
| --- | --- | --- | --- |
| Every working day | 85 kWh | 202 kWh | 302 kWh |
| Every day except Friday | 115 kWh | 232 kWh | 332 kWh |
| Never | 175 kWh | 350 kWh | 450 kWh |

The school buses bought under the Kangur programme are Solaris Urbino 12 electric with 260 to 350 kWh batteries (sustainable-bus.com). With the 80% depth of discharge Solaris gives (vision-mobility.de), that is 208 to 280 kWh of usable capacity. So the week closes in a typical winter with either battery as long as the buses charge at the depot every midday, and only with the largest battery if they skip Friday's midday charge. In a week of extreme frost no battery is enough: the workshop's evening hours add 36 kWh (4 × 9 kWh, Monday to Thursday) to the 266 kWh needed without it. That week needs one of the three paths below, or a workshop that waits until the buses are charged.

The battery sizes and consumption figures, and the timetable (routes 06:00–11:00 and 14:00–19:00, weekends at the depot), are assumptions to confirm with the operator.

### Three paths for the planner

Extreme frost, three buses, workshop included: the controller on the existing connection closes the day for two of the three buses (2/3, together the three get 76% of the energy they need). For all three, the options are a 50 kW connection, a stationary buffer that adds about 135 kWh a day, or buses with the usable battery from the weekly table. In a typical winter the day closes for two of the three as well (2/3, 86% of the energy), and the same options are a 45 kW connection or a buffer of about 68 kWh a day. A bigger connection without any control would have to carry the full charger power and the worst-case building load: 5 + 15 + 3 × 30 = 110 kW.

A bigger connection helps only up to the charger's own limit. When a bus needs more than the charger's 30 kW for the whole stay (more than about 220 km a day in extreme frost), neither a bigger connection nor a buffer closes the day, so the planner reports “charger power too low” instead of a connection size.

### What the three paths cost

Reference depot, net PLN, 10 years, no subsidy. The rates are in `data/params.json` (`koszty`), each with its source: the connection fee and the fixed network charge come from the Energa-Operator distribution tariff for 2026, the controller parts from shop prices. Installation and the battery price are estimates, listed there under `do_potwierdzenia`.

| Path | One-off | Fixed charges over 10 years | Total |
| --- | --- | --- | --- |
| Controller on the existing 40 kW connection | 5,132 | 0 | 5,132 |
| Controller and a 45 kW connection (typical winter) | 5,429 | 149,352 | 154,781 |
| Controller and a 50 kW connection (extreme frost) | 5,726 | 170,256 | 175,982 |
| Controller and a 76 kWh buffer (typical winter) | 110,972 | 0 | 110,972 |
| Controller and a 150 kWh buffer (extreme frost) | 214,712 | 0 | 214,712 |
| 110 kW connection, no controller | 4,155 | 421,104 | 425,259 |

The controller is a three-phase Modbus meter with current transformers (520), a mini-PC (812), a converter and cabling (300) and installation with commissioning (3,500).

The connection fee is small: 59.36 PLN for each added kW, so 10 kW more costs about 600 PLN. What costs is the tariff group. Up to 40 kW of contracted power a depot is in group C1x and pays 8.08 PLN per kW a month; above 40 kW it moves to C2x and pays 34.84 PLN per kW a month on all of its contracted power, not only on the added part. Going from 40 to 50 kW raises the fixed charge from 323 to 1,742 PLN a month. So the 40 kW of the reference depot is the border that the controller keeps the depot under.

What the table leaves out:

- C2x has lower network rates per kWh (0.2912 against 0.4045 PLN/kWh in the single-zone tariffs), which gives part of the difference back, depending on yearly consumption and the time-of-day tariff. In the single-zone tariffs a 50 kW connection in C21 costs the same as 40 kW in C11 at about 150 MWh a year. The planner compares fixed charges only, so read that column as the rise in fixed charges, not as the net change of the bill.
- Work on the depot's side of a bigger connection (switchboard, supply line, metering) and the charger price, which is the same in every path.
- Fees for exceeding contracted power. The operator monitors drawn power in groups C2x (the fee is the fixed rate times the sum of the ten largest 15-minute excesses in the month). In C1x it does so only where it finds it justified, so at 40 kW the practical limit is the main protection.

Other operators have other rates, so for the case outside Europe the planner gives quantities only.

### What matters most

Usable battery per bus in a week of extreme frost, with a midday break every working day and the workshop on working days (base 302 kWh), changing one assumption at a time (`python sim/sensitivity.py`):

| Assumption (base) | Lower / higher | Battery in extreme frost |
| --- | --- | --- |
| Buses (3) | 2 / 4 | 125 kWh / week does not close |
| Distance per bus (100 km) | 80 / 120 km | 132 / 472 kWh |
| Connection (40 kW) | 35 / 50 kW | 390 / 131 kWh |
| Consumption in frost (1.7 kWh/km) | 1.5 / 1.9 kWh/km | 202 / 402 kWh |
| Midday break (3 h) | none / 2 h / 4 h | 450 / 351 / 252 kWh |
| Night at the depot (11 h) | 10 / 12 h | 342 / 262 kWh |
| Building load (5 kW) | 3 / 8 kW | 267 / 355 kWh |
| Charging efficiency (0.9) | 0.85 / 0.95 | 332 / 271 kWh |

The fleet size, distance, connection power, midday break and winter consumption decide the result; the building load and charging efficiency matter less.

## Planner and live panel data

`sim/planer.py` is the single entry point for the planner app. Wrong input (a missing or unknown field, text instead of a number, a value out of range, hours off the 15-minute grid) raises a `ValueError` with a message in English that starts with the field name. You give it the fleet, distance, consumption, connection power, building load and depot hours; it returns how many vehicles are ready in the morning and with what share of their energy, the daily margin, winter (day and weekly battery), the three paths with costs, what happens without a controller, and the controller settings for that depot: setpoint and the fallback power per charger, ready as an OCPP `TxDefaultProfile`. Input and output format: `planner/README.md`.

Three cases are stored as planner inputs in `data/params.json`: the school bus depot (the reference depot), a truck operator and a depot on a weak grid outside Europe. Numbers we do not have yet are working values listed under `do_potwierdzenia` (“to confirm”) and will be replaced with data from the operators. Cost rates (meter, mini-PC, installation, connection fee per kW, fixed charges, buffer per kWh) are set in `data/params.json` with a source for each (see “What the three paths cost”); only the charger price is still empty. The planner always returns the quantities, and the amounts with 0%, 50% and 85% subsidy variants wherever it has the rates.

`data/plan_referencyjny.json` holds the planner results the project page shows: the school bus depot, and the same depot at the daily distances from our survey (`ankiety` in `data/params.json`).

`data/demo/` holds step-by-step runs of three scenarios (normal night, workshop spike, sensor failure at 22:00) for the live panel's demo mode, generated by `sim/demo.py`. Format: `controller/README.md`.

## License

MIT
