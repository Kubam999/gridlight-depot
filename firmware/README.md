# Firmware (ESP32-C3-Zero-M)

Two sketches:

| Sketch | What it is for |
| --- | --- |
| `gridlight/gridlight.ino` | the final firmware: JSON protocol over USB with the laptop controller, `fw_fallback`, power guard |
| `test_stanowiska/test_stanowiska.ino` | bench test console: bring up the hardware step by step with typed commands, no JSON |

Contract for both: `docs/architektura.md` (pins, current path, USB protocol, states, start-up order). The same protocol and state machine run in `controller/symulator.py`; `controller/test_sterownik.py` checks that the constants in `gridlight.ino` match `data/params.json`, the pin table and the simulator.

## Build and upload

Board: "ESP32C3 Dev Module", **USB CDC On Boot: Enabled**. No extra libraries.

Arduino IDE 2: Boards Manager → install "esp32 by Espressif Systems". Compiled with core 4.0.0 (`gridlight.ino` without warnings, 25% of program memory); the sketch also keeps the core 2.x calls for PWM and the RGB LED, open `firmware/gridlight/gridlight.ino`, select the board and the port, upload.

arduino-cli:

```bash
arduino-cli config add board_manager.additional_urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
```

```bash
arduino-cli core update-index && arduino-cli core install esp32:esp32
```

```bash
arduino-cli compile --fqbn esp32:esp32:esp32c3:CDCOnBoot=cdc firmware/gridlight
```

```bash
arduino-cli upload --fqbn esp32:esp32:esp32c3:CDCOnBoot=cdc -p /dev/cu.usbmodem1101 firmware/gridlight
```

If the upload does not start: hold BOOT, plug in the USB-C cable, release BOOT, upload again, then press RESET. Check the pins on the board before the first connection.

## What `gridlight.ino` does

| Pin | Function |
| --- | --- |
| GPIO 0 | ACS712 A through 10k/10k divider: controller measurement, sent as `i` |
| GPIO 1 | ACS712 B through 10k/10k divider: power guard, read only by the firmware |
| GPIO 3, 4, 5 | PWM outputs 1 to 3, 5 kHz, 10 bit |
| GPIO 6 | red alarm LED |
| GPIO 7 | main switch (office and workshop), off after start until `{"main":true}` |
| GPIO 10 | on-board RGB LED, status only |

GPIO 2, 8 and 9 are not used (boot strapping pins).

- **Start:** all four transistors off, both sensors tared (3000 samples each). A zero outside 1000 to 1500 mV (OUT wire not connected at start) is replaced by the nominal 1250 mV, so the missing sensor shows up as about −13 A instead of a fake 0 A.
- **Every 100 ms** one line to the laptop: `{"t":12345,"i":0.950,"ok":true,"duty":[0.367,0.367,0.367],"state":"normal"}`. `i` and the guard use the mean of all samples in that 100 ms window (hundreds of PWM periods). `ok` is false when the sensor A mean is outside −0.2 to 1.6 A. `duty` is what is really on the outputs. If nobody reads the USB port, the line is skipped so the loop and the guard never wait for the laptop.
- **Commands** (one JSON line each): `{"duty":[d1,d2,d3],"state":"normal|hold|safe"}`, `{"main":true|false}`, `{"safe_duty":[d1,d2,d3]}`, `{"reset":true}`.
- **States**, highest priority first:
  - `tripped`: sensor B above 1.0 A for more than 1 s, from any state. All four transistors off, alarm LED on steadily, RGB red. `duty` and `main` are ignored; only `{"reset":true}` leaves it (outputs and main switch off, no new tare, `safe_duty` kept). Extra fail-safe beyond the contract: an implausible sensor B reading (below −0.2 A, for example the OUT wire of sensor B unplugged) for more than 1 s also trips, because the guard cannot work without its sensor.
  - `fw_fallback`: no `duty` command for 3 s. Outputs at `safe_duty` (off until the laptop has sent it), alarm LED blinks at 1 Hz, RGB blinks orange. The first valid `duty` command ends it.
  - `normal`, `hold`, `safe`: repeated from the laptop's last `duty` command. RGB green, yellow, purple.
- **Sum of the three outputs (0.9 A):** the laptop clips it, because only the laptop knows the channel calibration. The firmware's hard limit is the power guard on sensor B.

Numbers copied from `data/params.json` are listed with their source at the top of `gridlight.ino`. C++ on the board does not read the JSON file, so a change there needs a change here too (the controller tests fail until it is done).

## ACS712 measurement

- The sensor gives 185 mV/A around half its supply. After the 10 kΩ / 10 kΩ divider that is 92.5 mV/A around about 1.25 V.
- The margin between setpoint and limit is 0.05 A (2 kW between 0.95 A and 1.0 A), about 4.6 mV at the ADC input. That is small compared with sensor and ADC noise, so:
  - every reading is the mean of many samples;
  - both sensors are tared at every start, with outputs and main switch off (the sensor is ratiometric and the USB 5 V moves);
  - calibrate the scale of both sensors with a multimeter at three points (0, about 0.5 A, about 1.0 A).
- Measure the spread of the reading on the bench before recording. If it is comparable with 0.05 A, we need to know before the workshop scene.
- Sensor A OUT wire unplugged: the divider pulls the input to 0 V, the reading is about −13 A, `ok` is false and the controller goes to safe mode. Sensor B keeps measuring, so the power guard also works in this scene.
- With PWM at about 5 kHz, the mean of samples over many periods gives the mean current of the strips.

## Bench test console

`firmware/test_stanowiska/test_stanowiska.ino` brings up the hardware step by step before the final firmware: both ACS712 readings (with tare and the measured zero in mV), three PWM channels, main switch, alarm LED, channel calibration (command `k`) and the power guard on sensor B (1.0 A for more than 1 s → `TRIPPED`, leave with `r`). Type commands in the Arduino serial monitor (115200, "New Line"), `?` lists them. No JSON protocol and no `fw_fallback`. Numbers copied from `data/params.json` (section `stanowisko`) are listed at the top of the file. Use it first on a new bench: it prints the tare values, which the final firmware does not.
