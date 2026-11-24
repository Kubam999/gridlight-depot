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
python gridlight_sim.py          # scenario, safe-mode, weekly and three-path tables
pytest -q                        # tests against data/expected_results.json
python gridlight_sim.py --json   # regenerate expected results after a deliberate change in data/params.json
python sensitivity.py            # which assumption moves the result most
```

## Reference depot

Three school buses, 100 km a day each, a 40 kW connection with a 5 kW building load, three DC chargers (up to 15 kW per bus). The controller holds the whole depot at a 38 kW setpoint, 2 kW below the limit. Daily need is about 384 kWh; 33 kW over a 14-hour stay (night plus midday break) gives 462 kWh, a 20% margin.

| Scenario | Fixed 3×10 kW | Fixed 3×6.7 kW | GridLight controller |
| --- | --- | --- | --- |
| Normal day (14 h) | 3/3 | 0/3 | 3/3 |
| Night only (11 h) | 0/3 | 0/3 | 0/3, 21 kWh short |
| Workshop spike, +15 kW for 2 h | connection trips | 0/3 | 3/3 |
| Bus 3 returns 3 h late | 2/3 | 0/3 | 3/3 |
| Current sensor fails (hourly-profile safe mode) | 3/3 | 0/3 | 3/3 |

Buses ready for departure (128 kWh each). Simulation step 15 minutes. At a 38 kW setpoint the night alone is not enough: the buses need about an hour of charging at the midday break.

### Safe mode when the current sensor fails

Sensor down for the whole 14-hour window, 38 kW setpoint.

| Variant | Quiet building | Workshop at its usual hours | Workshop at unusual hours |
| --- | --- | --- | --- |
| Fixed 3×10 kW, no measurement | 3/3 | connection trips | connection trips |
| Worst-case building (20 kW) | 0/3, 132 kWh short | 0/3, connection safe | 0/3, connection safe |
| Last reading + 3 kW for 30 min | 0/3, 126 kWh short | connection trips | 0/3, connection safe |
| Hourly profile: 7-day maximum + 3 kW (chosen) | 3/3 | 3/3 | connection trips |

Without a measurement no variant guarantees both 3/3 and a safe connection. The hourly profile covers a typical day and fails only when the building behaves unlike the past week, so safe mode always raises an alarm, and a real depot adds a second, independent meter.

### Winter: weekly battery balance

In winter (1.7 kWh/km) a bus uses 170 kWh a day, while the 38 kW setpoint puts about 139 kWh into its battery over the night and the midday break. The deficit builds up from Monday to Friday and the weekend refills it. Usable battery each bus needs:

| Midday break at the depot | Average (1.15 kWh/km) | Winter (1.7 kWh/km) |
| --- | --- | --- |
| Every working day | 85 kWh | 266 kWh |
| Every day except Friday | 115 kWh | 296 kWh |
| Never | 139 kWh | 414 kWh |

The timetable (routes 06:00–11:00 and 14:00–19:00, weekends at the depot) is an assumption to confirm with the operator.

### Three paths for the planner

Winter, three buses: the controller on the existing connection closes the day for two buses. For all three, the options are a 48 kW connection, a stationary buffer that adds about 105 kWh a day, or buses with the usable battery from the weekly table.

### What matters most

Usable winter battery per bus with a midday break every working day (base 266 kWh), changing one assumption at a time (`python sim/sensitivity.py`):

| Assumption (base) | Lower / higher | Winter battery |
| --- | --- | --- |
| Buses (3) | 2 / 4 | 130 / 412 kWh |
| Distance per bus (100 km) | 80 / 120 km | 106 / 436 kWh |
| Connection (40 kW) | 35 / 50 kW | 354 / 131 kWh |
| Winter consumption (1.7 kWh/km) | 1.5 / 1.9 kWh/km | 166 / 366 kWh |
| Midday break (3 h) | none / 2 h / 4 h | 414 / 315 / 216 kWh |
| Night at the depot (11 h) | 10 / 12 h | 306 / 226 kWh |
| Building load (5 kW) | 3 / 8 kW | 231 / 319 kWh |
| Charging efficiency (0.9) | 0.85 / 0.95 | 298 / 233 kWh |

The fleet size, distance, connection power, midday break and winter consumption decide the result; the building load and charging efficiency matter less.

## License

MIT
