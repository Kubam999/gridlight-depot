# 3D walkthrough of the reference depot

A web page (three.js 0.170, bundled in `vendor/three/`, MIT) that flies through the 3D model of the reference depot in seven stops and lights the model with the simulation results from `data/demo/*.json`. Numbers in captions come from `data/params.json`; nothing is typed into the page.

## Run it

From the repository root:

```
python3 -m http.server 8000
```

Then open http://localhost:8000/presentation/. The page needs a web server because it loads the model and the JSON files with `fetch`; opening `index.html` as a file does not work.

Keys: ← and → move between stops, space plays or pauses the timeline.

## Swapping the model

The page always loads `model/gridlight_depot.glb`. To use a newer model, replace that file and reload. Nothing else changes.

For a quick test of another file without replacing it: `index.html?model=model/other.glb`.

The page relies on the names from the guidelines "Model 3D zajezdni: wytyczne" (team Drive, folder "06 Grafiki i 3D / Model 3D zajezdni"):

| What the page needs | How it uses it |
|---|---|
| Objects `BUS_1..3`, `CHARGER_1..3`, `CABLE_1..3`, `POWER_LINE_1..3`, `DATA_LINE_1..3`, `POWER_LINE_MAIN`, `GRID_BOX`, `CONTROLLER`, `WORKSHOP_DOOR`, `BUILDING_OFFICE` | light driven by the simulation step |
| Cameras `CAM_01..CAM_07` | the seven stops; flights go only between neighbouring numbers |
| Materials `EM_*` (for example `EM_BUS_1`, `EM_POWER_MAIN`, `EM_DATA`, `EM_ALARM`) | if present, the page changes their emission strength; if missing, it assigns its own glowing material to the whole object |
| Objects `LAMP_*` | a warm point light at the top of each lamp; without lamps the page adds two lights over the yard |
| `POWER_LINE_*`, `DATA_LINE_*`, `BUFFER` | the "Power lines" and "Buffer" toggles (the `OVERLAY` collection does not survive the export to `.glb`, so the page finds these by name) |

Materials named `Material`, `Material.001` and so on, or with no name, count as placeholders and get a neutral colour from the page. Any other material from the file is kept as it is.

The browser console lists which glowing parts use `EM_` materials from the file (`:EM`) and which use the page's own (`:code`), and warns about missing objects.

## Light means data

| Colour | Meaning |
|---|---|
| amber | power going to each bus: charger, cable, feeder line and the bus itself, proportional to `moc_kw` |
| cyan | the connection and the controller: main line proportional to `pobor_kw` against the limit, data lines pulse while the controller works |
| red | over the contracted power (main line and connection box) or the controller's alarm |
| warm white | workshop door, proportional to the workshop load; office windows |

## Stops

| # | Camera | Story | Simulation |
|---|---|---|---|
| 1 | `CAM_01_OVERVIEW` | the depot and the gap: full-power charging vs the connection | normal night, 19:00 |
| 2 | `CAM_02_GRID_BOX` | everything passes the operator's meter; tariff threshold | normal night, 19:00–20:00 |
| 3 | `CAM_03_SWITCHBOARD` | the controller measures the whole depot; the meter fails and safe mode takes over | sensor failure, 21:00–23:00 |
| 4 | `CAM_04_CHARGERS` | the chargers share what is left | normal night, 19:00–21:00 |
| 5 | `CAM_05_BUS` | every bus is ready by the end of the stay | normal night, whole window, faster |
| 6 | `CAM_06_WORKSHOP` | the workshop switches on; compare the three modes | workshop, 19:00–21:30, with the results table |
| 7 | `CAM_07_TOP` | the whole picture, lines and buffer shown, all results | all scenarios |

Edit the stops in `makeStops()` in `index.html`.
