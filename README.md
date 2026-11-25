# GridLight Depot

A low-cost, open kit that lets small bus and truck depots go electric on the grid connection they already have.

Entry for the WFEO Hackathon 2027, Challenge 2: Clean Mobility and Energy Transition (SDG 7).

## What is here

| Folder | Content |
| --- | --- |
| `data/` | reference depot and three planner cases (`params.json`), expected results, demo runs for the live panel (`demo/`) |
| `sim/` | core power-sharing logic and charging-window simulation, planner entry point (`planer.py`), demo runs (`demo.py`), with tests |
| `firmware/` | ESP32-C3 firmware: current measurement (ACS712), PWM outputs, main switch and alarm, USB protocol, safe state |
| `controller/` | laptop controller: measures the connection, shares free power, logs data |
| `planner/` | web planner: how many vehicles fit on an existing connection, winter check, three paths |
| `docs/` | architecture, wiring, USB protocol, 3D model of the test bench |

## Quick start

```bash
cd sim
python gridlight_sim.py          # scenario, threshold, safe-mode, weekly and three-path tables
pytest -q                        # tests against data/expected_results.json
python gridlight_sim.py --json   # regenerate expected results after a deliberate change in data/params.json
python sensitivity.py            # which assumption moves the result most
python planer.py                 # planner results for the three cases (JSON)
python planer.py my_depot.json   # planner results for your own depot (input format in planner/README.md)
python demo.py                   # regenerate step-by-step demo runs for the live panel (data/demo/)
```

## Reference depot

Three school buses, 100 km a day each, a 40 kW contracted connection (58 A per phase behind a 63 A main protection) with a 5 kW building load, three 30 kW DC chargers and a workshop that adds 15 kW for two hours when the buses come back. The controller holds the whole depot at a 38 kW setpoint, 2 kW below the limit. Daily need is about 384 kWh; 33 kW over a 14-hour stay (night plus midday break) gives 462 kWh, and the workshop's two evening hours take 30 kWh of that, which leaves a margin of 49 kWh (13%).

### Charger

Alfen DC Charger 30 kW: one CCS2 connector, 30 kW DC output, OCPP 1.6J ([datasheet](https://info.alfen.com/hubfs/Alfen%20DC%20Charger%2030%20kW-datasheet.pdf)). The controller needs OCPP smart charging (`SetChargingProfile` with a `TxDefaultProfile`), which the datasheet does not state explicitly, so it is a condition of purchase to confirm with the manufacturer. Fallback: Sungrow IDC30E (30 kW, CCS2, OCPP 1.6J, load management in the [datasheet](https://info-support.sungrowpower.com/application/pdf/2025/08/04/DS_20250722_IDC30E_Datasheet_V2_EN.pdf)). The 30 kW charger power is used everywhere: parameters, the uncontrolled scenario, costs and the single-line diagram.

The main comparison is the safe fixed split against the controller. Without a controller, the only fixed split that never exceeds the contracted power is sized for the worst-case building load (3×6.7 kW), and it never gets a single bus ready. The controller uses the power the building leaves free and gets all three ready.

| Scenario | Safe fixed split, 3×6.7 kW | GridLight controller | Fixed 3×10 kW (not safe) |
| --- | --- | --- | --- |
| Normal day (14 h) | 0/3 | 3/3 | 3/3 |
| Night only (11 h) | 0/3, 57% of the energy | 0/3, 95% of the energy (21 kWh short) | 0/3, 86% of the energy |
| Workshop spike, +15 kW for 2 h | 0/3 | 3/3 | 3/3, but 2 h at 125% of contracted power |
| Bus 3 returns 3 h late | 0/3 | 3/3 | 2/3 |
| Current sensor fails (hourly-profile safe mode) | 0/3 | 3/3 | 3/3 |

Buses ready for departure (128 kWh each). Simulation step 15 minutes. At a 38 kW setpoint the night alone is not enough: the buses get 95% of their energy and need about an hour of charging at the midday break.

### Exceeding contracted power is not a trip

With a fixed 3×10 kW split the workshop spike takes the depot to 50 kW. That is 72 A on a 63 A protection, 1.15 times its rated current, and it does not have to trip: a circuit breaker holds 1.13 times its rated current for at least an hour, and a gG fuse operates reliably only from 1.6 times. So the simulation separates two events:

- exceeding contracted power (above 40 kW): charging goes on, and we count the time and energy above the limit, here 2 h and 20 kWh;
- a trip (above 1.45 × 63 A, about 63 kW): charging stops for the rest of the stay.

Three chargers running uncontrolled at 30 kW each plus the building draw 95 kW (137 A), or 110 kW while the workshop runs, and do trip the connection. Without a controller, chargers up to 19.4 kW each would only exceed the contracted power with the office alone, and up to 14.4 kW while the workshop runs; anything above trips. So with the chargers a depot would really buy, a depot without control does not just pay for exceeding its contracted power, it loses the connection. The protection type and rating are assumptions to confirm with the operator.

### Safe mode when the current sensor fails

Sensor down for the whole 14-hour window, 38 kW setpoint.

| Variant | Quiet building | Workshop at its usual hours | Workshop at unusual hours |
| --- | --- | --- | --- |
| Fixed 3×10 kW, no measurement | 3/3 | 3/3, 2 h at 125% | 3/3, 2 h at 125% |
| Worst-case building (20 kW) | 0/3, 132 kWh short | 0/3, within the limit | 0/3, within the limit |
| Last reading + 3 kW for 30 min | 0/3, 126 kWh short | 0/3, 30 min at 125% | 0/3, within the limit |
| Hourly profile: 7-day maximum + 3 kW (chosen) | 3/3 | 3/3 | 3/3, 2 h at 125% |

“At 125%” means the depot draws 50 kW against 40 kW of contracted power. Without a measurement no variant guarantees both 3/3 and staying within contracted power. The hourly profile covers a typical day and exceeds the limit only when the building behaves unlike the past week, so safe mode always raises an alarm, and a real depot adds a second, independent meter. The test bench has one: a second current sensor on the operator's side of the connection.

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

Extreme frost, three buses, workshop included: the controller on the existing connection closes the day for two buses. For all three, the options are a 50 kW connection, a stationary buffer that adds about 135 kWh a day, or buses with the usable battery from the weekly table. In a typical winter the same options are a 45 kW connection or a buffer of about 68 kWh a day. A bigger connection without any control would have to carry the full charger power and the worst-case building load: 5 + 15 + 3 × 30 = 110 kW.

A bigger connection helps only up to the charger's own limit. When a bus needs more than the charger's 30 kW for the whole stay (more than about 220 km a day in extreme frost), neither a bigger connection nor a buffer closes the day, so the planner reports “charger power too low” instead of a connection size.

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

`sim/planer.py` is the single entry point for the planner app. You give it the fleet, distance, consumption, connection power, building load and depot hours; it returns how many vehicles are ready in the morning and with what share of their energy, the daily margin, winter (day and weekly battery), the three paths with costs, what happens without a controller, and the controller settings for that depot: setpoint and the fallback power per charger, ready as an OCPP `TxDefaultProfile`. Input and output format: `planner/README.md`.

Three cases are stored as planner inputs in `data/params.json`: the school bus depot (the reference depot), a truck operator and a depot on a weak grid outside Europe. Numbers we do not have yet are working values listed under `do_potwierdzenia` (“to confirm”) and will be replaced with data from the operators. Cost rates (meter, mini-PC, installation, connection fee per kW, fixed charges, buffer per kWh) stay empty until we have them from the tariff and quotes; the planner always returns the quantities and fills in the amounts once the rates are set, with 0%, 50% and 85% subsidy variants.

`data/demo/` holds step-by-step runs of three scenarios (normal night, workshop spike, sensor failure at 22:00) for the live panel's demo mode, generated by `sim/demo.py`. Format: `controller/README.md`.

## License

MIT
