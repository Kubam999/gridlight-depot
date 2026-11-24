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
python gridlight_sim.py   # scenario table
pytest -q                 # tests against data/expected_results.json
```

## Reference depot

Three school buses, 100 km a day each, 40 kW connection (5 kW building), one 40 kW DC charger with three outputs. Daily need about 384 kWh; 35 kW over a 14-hour stay gives 490 kWh.

| Scenario | Fixed 3×10 kW | Fixed 3×6.7 kW | GridLight controller |
| --- | --- | --- | --- |
| Normal day (14 h) | 3/3 | 0/3 | 3/3 |
| Night only (11 h) | 0/3 | 0/3 | 3/3 |
| Workshop spike, +15 kW for 2 h | connection trips | 0/3 | 3/3 |
| Bus 3 returns 3 h late | 2/3 | 0/3 | 3/3 |

Buses ready for departure (128 kWh each). Simulation step 15 minutes.

## License

MIT
