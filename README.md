# GridLight Depot

A low-cost, open kit that lets small bus and truck depots go electric on the grid connection they already have.

Entry for the WFEO Hackathon 2027, Challenge 2: Clean Mobility and Energy Transition (SDG 7).

## What is here

| Folder | Content |
| --- | --- |
| `data/` | reference depot parameters (`params.json`) and expected simulation results |
| `sim/` | core power-sharing logic and charging-window simulation, with tests |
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
```

## Reference depot

Three school buses, 100 km a day each, a 40 kW contracted connection (58 A per phase behind a 63 A main protection) with a 5 kW building load, three DC chargers (up to 15 kW per bus). The controller holds the whole depot at a 38 kW setpoint, 2 kW below the limit. Daily need is about 384 kWh; 33 kW over a 14-hour stay (night plus midday break) gives 462 kWh, a 20% margin.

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

Three chargers running uncontrolled at 30 kW each plus the building draw 95 kW (137 A) and do trip the connection. The protection type and rating, and the 30 kW charger, are assumptions to confirm with the operator.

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

The 38 kW setpoint puts about 139 kWh into each battery over the night and the midday break. In a typical winter week (1.5 kWh/km, an assumption to confirm) a bus uses 150 kWh a day; in a week of extreme frost (1.7 kWh/km, the maximum Solaris gives for very cold days) it uses 170 kWh. The deficit builds up from Monday to Friday and the weekend refills it. Usable battery each bus needs:

| Midday break at the depot | Average (1.15 kWh/km) | Typical winter (1.5 kWh/km) | Extreme frost (1.7 kWh/km) |
| --- | --- | --- | --- |
| Every working day | 85 kWh | 166 kWh | 266 kWh |
| Every day except Friday | 115 kWh | 196 kWh | 296 kWh |
| Never | 139 kWh | 314 kWh | 414 kWh |

The school buses bought under the Kangur programme are Solaris Urbino 12 electric with 260 to 350 kWh batteries (sustainable-bus.com). With the 80% depth of discharge Solaris gives (vision-mobility.de), that is 208 to 280 kWh of usable capacity. So the week closes in a typical winter, with either battery, as long as the buses charge at the depot at midday. In a week of extreme frost it closes only with the largest battery and charging every midday.

The battery sizes and consumption figures, and the timetable (routes 06:00–11:00 and 14:00–19:00, weekends at the depot), are assumptions to confirm with the operator.

### Three paths for the planner

Extreme frost, three buses: the controller on the existing connection closes the day for two buses. For all three, the options are a 48 kW connection, a stationary buffer that adds about 105 kWh a day, or buses with the usable battery from the weekly table. In a typical winter the same options are a 43 kW connection or a buffer of about 38 kWh a day.

A bigger connection helps only up to the charger's own limit. When a bus needs more than 15 kW for the whole stay (120 km a day in extreme frost needs 16.2 kW), neither a bigger connection nor a buffer closes the day, so the planner reports “charger power too low” instead of a connection size.

### What matters most

Usable battery per bus in a week of extreme frost, with a midday break every working day (base 266 kWh), changing one assumption at a time (`python sim/sensitivity.py`):

| Assumption (base) | Lower / higher | Battery in extreme frost |
| --- | --- | --- |
| Buses (3) | 2 / 4 | 130 / 412 kWh |
| Distance per bus (100 km) | 80 / 120 km | 106 / 436 kWh |
| Connection (40 kW) | 35 / 50 kW | 354 / 131 kWh |
| Consumption in frost (1.7 kWh/km) | 1.5 / 1.9 kWh/km | 166 / 366 kWh |
| Midday break (3 h) | none / 2 h / 4 h | 414 / 315 / 216 kWh |
| Night at the depot (11 h) | 10 / 12 h | 306 / 226 kWh |
| Building load (5 kW) | 3 / 8 kW | 231 / 319 kWh |
| Charging efficiency (0.9) | 0.85 / 0.95 | 298 / 233 kWh |

The fleet size, distance, connection power, midday break and winter consumption decide the result; the building load and charging efficiency matter less.

## License

MIT
