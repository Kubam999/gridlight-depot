"""Sterownik GridLight Depot na laptopie: stanowisko 12 V (prawdziwe ESP32 albo symulator).

Kontrakt: docs/architektura.md („Protokół USB”, „Kolejność przy starcie”, „Algorytm sterownika”).
Podział mocy liczy tylko rdzeń (sim/gridlight_sim.allocate i fixed_split_kw); tu nie ma własnej logiki podziału.
Liczby z data/params.json (przez sim.bench_values) i z data/profil_budynku.json.

Uruchom:
  python controller/sterownik.py --sym                          # symulowane stanowisko, bez płytki
  python controller/sterownik.py --port /dev/cu.usbmodem1101    # prawdziwe ESP32 (pyserial)
  python controller/sterownik.py --sym --wirtualny --czas 60 --zdarzenia 10:warsztat,25:warsztat
                                                                # szybki przebieg w czasie wirtualnym, bez ekranu

Rdzeń (klasa Sterownik) dostaje czas jako argument: ten sam kod działa w czasie rzeczywistym i w testach.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "sim"))
sys.path.insert(0, str(HERE))
import gridlight_sim as g  # noqa: E402
import symulator  # noqa: E402

PROFILE_PATH = ROOT / "data" / "profil_budynku.json"
LOG_DIR = ROOT / "logs"
CALIB_PATH = LOG_DIR / "kalibracja.json"

# --- Stałe pętli (docs/architektura.md; to nie są dane zajezdni) ---
LOOP_S = 0.2                 # pętla sterownika co ok. 200 ms
STALE_S = 0.35               # brak poprawnej wiadomości dłużej niż tyle (ok. 3 raporty): już nie „normal”
CAL_SETTLE_S = 0.6           # kalibracja: tyle czekamy po zmianie wypełnienia
CAL_MEASURE_S = 1.0          # i tyle uśredniamy odczyt
CAL_MIN_SAMPLES = 5
CAL_MIN_A = 0.02             # kanał o mniejszym prądzie przy duty 1,0 uznajemy za niepodłączony
DUTY_TOL = 0.002             # ok. 2 kroki PWM 10 bit: „to samo wypełnienie” w dwóch kolejnych raportach

MODES = ("ctl", "s67", "s10", "zegar")
MODE_KEYS = {"1": "ctl", "2": "s67", "3": "s10", "4": "zegar"}
MODE_TEXT = {
    "ctl": "controller (measures and shares free power)",
    "s67": "fixed split, worst case (no measurement)",
    "s10": "fixed 3 x 10 kW (no measurement)",
    "zegar": "clock schedule (no measurement)",
}

CSV_COLUMNS = ["czas_s", "t_esp", "zegar_sceny", "tryb", "stan", "stan_sterownika", "ok", "i_a", "budynek_a",
               "budynek_przyjety_a", "duty_1", "duty_2", "duty_3", "prad_1_a", "prad_2_a", "prad_3_a",
               "warsztat", "glowny", "model_a", "wyciszony", "zdarzenie"]


# ---------------------------------------------------------------- obliczenia (czyste funkcje)

def load_profile(path: Path = PROFILE_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def safe_building_kw(p: dict, profile: dict, clock_h: float, since_failure_h: float = 0.0,
                     last_kw: float | None = None) -> float:
    """Pobór budynku przyjęty w stanie safe (kW) o godzinie zegara sceny.

    Wariant 'profil' (sterownik.tryb_bezpieczny): profil godzinowy z data/profil_budynku.json + margines,
    bez historii najgorszy przypadek. To te same liczby co sim.safe_building_kw('profil', ...) w godzinach
    postoju (sprawdza test), ale na całą dobę zegara, bo rdzeń liczy profil na osi czasu okna ładowania.
    Inne warianty liczy bezpośrednio sim.safe_building_kw."""
    c = p["sterownik"]
    mode = c["tryb_bezpieczny"]
    if mode == "profil":
        kw = profile["kw"][int(clock_h) % 24]
        return g.worst_building_kw(p) if kw is None else kw + c["margines_bezpieczny_kw"]
    t = g.window_time(clock_h, p)
    last = p["zajezdnia"]["budynek_bazowy_kw"] if last_kw is None else last_kw
    return g.safe_building_kw(mode, p, 0.0 if t is None else t, since_failure_h, last)


def to_duty(amps: list[float], calib: list[float], p: dict) -> list[float]:
    """Prąd kanału → wypełnienie: prąd_k / kalibracja_k, obcięte do 0..1 i do limitu sumy trzech wyjść."""
    duty = [min(1.0, max(0.0, a / c)) if c >= CAL_MIN_A else 0.0 for a, c in zip(amps, calib)]
    total = sum(c * d for c, d in zip(calib, duty))
    cap = p["stanowisko"]["maks_suma_wyjsc_a"]
    if total > cap:
        duty = [d * cap / total for d in duty]
    return duty


def ctl_amps(building_a: float, calib: list[float], p: dict) -> list[float]:
    """Tryb ctl: sim.allocate w jednostkach stanowiska (A). can_take_kw puste: taśma bierze, ile dostanie."""
    b = g.bench_values(p)
    needs = [c >= CAL_MIN_A for c in calib]
    return g.allocate(b["nastawa_a"], building_a, needs, b["wyjscie_maks_a"])


def fixed_amps(mode: str, clock_h: float, calib: list[float], p: dict) -> list[float]:
    """Tryby bez pomiaru (s67, s10, zegar): sim.fixed_split_kw w amperach stanowiska."""
    t = g.window_time(clock_h, p)
    each = g.fixed_split_kw(mode, 0.0 if t is None else t, p) / p["stanowisko"]["skala_kw_na_amper"]
    return [each if c >= CAL_MIN_A else 0.0 for c in calib]


def clock_text(h: float) -> str:
    m = int(round(h * 60)) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


# ---------------------------------------------------------------- rdzeń sterownika

class Sterownik:
    """Stan sterownika. on_line() przyjmuje wiadomość z ESP32, poll() zwraca komendy do wysłania."""

    def __init__(self, p: dict | None = None, profile: dict | None = None, mode: str = "ctl",
                 speed: float = 60.0, calib: list[float] | None = None, now: float = 0.0,
                 log_path: Path | None = None, start_h: float | None = None):
        self.p = p or g.load_params()
        self.profile = profile or load_profile()
        self.bench = g.bench_values(self.p)
        s = self.p["stanowisko"]
        self.scale = s["skala_kw_na_amper"]
        self.limit_a = s["limit_a"]
        self.hold_s = self.p["sterownik"]["przetrzymanie_odczytu_stanowisko_s"]
        self.mode = mode
        self.t0 = now

        self.phase = "waiting"            # waiting → calibration → running
        self.calib = list(calib) if calib else None
        self.calib_measured = False
        self._cal_steps: list = []
        self._cal_step_start = 0.0
        self._cal_samples: list[float] = []
        self._cal_means: list[float] = []

        self.msg: dict | None = None
        self.msg_time = None
        self.fw_state = None
        self._prev_reported = None
        self.t_last_ok = None
        self.ok = False
        self.building_a: float | None = None   # ostatni pomiar budynku
        self._building_hist: deque = deque(maxlen=20)   # (czas, pomiar budynku) z ostatnich kilku sekund
        self.assumed_a: float | None = None    # budynek przyjęty w ostatnim obiegu
        self.measure_from = 0.0                # pomiary budynku sprzed tej chwili są nieważne (wyłącznik główny)
        self.state = "normal"
        self.duty = [0.0, 0.0, 0.0]
        self.main_sent = False
        self.safe_duty: list[float] | None = None
        self.esp_t = None                      # pole t z ESP32 (ms od startu płytki)
        self.esp_restarts = 0
        self._restart_pending = False
        self.mute = False
        self.workshop = False                  # znacznik operatora (model w logu); w symulatorze stan prawdziwy
        self.reset_requested = False
        self.next_loop = now

        # zegar sceny: domyślnie od przyjazdu autobusów (tydzien.przyjazd_h, 19:00)
        self.start_h = float(self.p["tydzien"]["przyjazd_h"] if start_h is None else start_h)
        self.scene_base_t = now
        self.scene_base_h = self.start_h
        self.speed = speed

        self.events: deque = deque(maxlen=8)
        self._pending_event: list[str] = []
        self.history: list[dict] = []          # wiersze logu (także dla testów)
        self.sent: list[tuple[float, str]] = []
        self._log_file = None
        self._log = None
        if log_path:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log_file = open(log_path, "w", newline="", encoding="utf-8")
            self._log = csv.DictWriter(self._log_file, fieldnames=CSV_COLUMNS)
            self._log.writeheader()
        self.log_path = log_path

    # ------------------------------------------------------------ pomocnicze
    def note(self, now: float, text: str) -> None:
        self.events.append(f"{now - self.t0:7.1f} s  {text}")
        self._pending_event.append(text)

    def scene_h(self, now: float) -> float:
        return (self.scene_base_h + (now - self.scene_base_t) * self.speed / 3600.0) % 24

    def set_speed(self, now: float, speed: float) -> None:
        self.scene_base_h, self.scene_base_t = self.scene_h(now), now
        self.speed = max(1.0, speed)

    def restart_clock(self, now: float) -> None:
        self.scene_base_h, self.scene_base_t = self.start_h, now
        self.note(now, "scene clock restarted at " + clock_text(self.scene_base_h))

    def set_mode(self, now: float, mode: str) -> None:
        if mode in MODES and mode != self.mode:
            self.mode = mode
            self.note(now, f"mode {mode}")

    def _send(self, out: list, now: float, obj: dict) -> None:
        line = json.dumps(obj, separators=(",", ":"))
        out.append(line)
        self.sent.append((now, line))

    # ------------------------------------------------------------ wejście z ESP32
    def on_line(self, line: str, now: float) -> None:
        try:
            msg = json.loads(line)
        except (ValueError, TypeError):
            return                              # np. komunikaty startowe płytki
        if not isinstance(msg, dict) or not {"i", "ok", "duty", "state"} <= msg.keys():
            return
        t_esp = msg.get("t")
        if isinstance(t_esp, (int, float)) and self.esp_t is not None and t_esp < self.esp_t:
            # t się cofnęło: płytka wystartowała od nowa (np. zakłócenie przy przełączaniu warsztatu).
            # Po starcie firmware trzyma wyłącznik główny wyłączony i nie zna safe_duty, więc wysyłamy je znowu.
            self.esp_restarts += 1
            self._restart_pending = True
            self._prev_reported = None
            self.building_a = None
            self._building_hist.clear()
            self.note(now, f"ESP32 RESTARTED (t {self.esp_t} -> {t_esp} ms), sending safe_duty and main again")
        if isinstance(t_esp, (int, float)):
            self.esp_t = t_esp
        duty = msg["duty"]
        clean = (self._prev_reported is not None
                 and all(abs(a - b) <= DUTY_TOL for a, b in zip(duty, self._prev_reported)))
        self._prev_reported = duty
        if msg["state"] != self.fw_state:
            if self.fw_state is not None:
                self.note(now, f"ESP32 state {self.fw_state} -> {msg['state']}")
            self.fw_state = msg["state"]
        self.msg, self.msg_time = msg, now
        self.ok = bool(msg["ok"])
        if self.ok:
            self.t_last_ok = now
        if self.phase == "calibration":
            self._cal_sample(msg, clean, now)
        elif (self.phase == "running" and self.ok and clean and msg["state"] != "tripped"
              and now >= self.measure_from):
            # budynek = i − Σ kalibracja_k × duty_k; z raportu, w którym całe okno 100 ms miało to samo duty
            self.building_a = msg["i"] - sum(c * d for c, d in zip(self.calib, duty))
            self._building_hist.append((now, self.building_a))

    # ------------------------------------------------------------ kalibracja
    def _start_calibration(self, now: float, out: list) -> None:
        self.phase = "calibration"
        self._cal_steps = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        self._cal_means = []
        self._cal_samples = []
        self._cal_step_start = now
        self.duty = list(self._cal_steps[0])
        self._send(out, now, {"main": False})
        self.main_sent = False
        self.note(now, "calibration: main switch off, each channel at duty 1.0 in turn")

    def _cal_sample(self, msg: dict, clean: bool, now: float) -> None:
        if not self._cal_steps or now < self._cal_step_start + CAL_SETTLE_S:
            return
        if not msg["ok"] or msg["state"] == "tripped":
            self._cal_samples = []
            self._cal_step_start = now          # czekamy na poprawny odczyt
            return
        target = self._cal_steps[0]
        if clean and all(abs(a - b) <= DUTY_TOL for a, b in zip(msg["duty"], target)):
            self._cal_samples.append(msg["i"])

    def _calibration_poll(self, now: float, out: list) -> None:
        if (now >= self._cal_step_start + CAL_SETTLE_S + CAL_MEASURE_S
                and len(self._cal_samples) >= CAL_MIN_SAMPLES):
            self._cal_means.append(sum(self._cal_samples) / len(self._cal_samples))
            self._cal_steps.pop(0)
            self._cal_samples = []
            self._cal_step_start = now
            if not self._cal_steps:
                base = self._cal_means[0]
                self.calib = [round(m - base, 4) for m in self._cal_means[1:]]
                self.calib_measured = True
                self.note(now, "calibration done: " + ", ".join(f"{c:.3f} A" for c in self.calib))
                for k, c in enumerate(self.calib):
                    if c < CAL_MIN_A:
                        self.note(now, f"WARNING channel {k + 1} draws {c:.3f} A at duty 1.0: not connected?")
                self._start_running(now, out)
                return
        if self._cal_steps:
            self.duty = list(self._cal_steps[0])
            self._send(out, now, {"duty": self.duty, "state": "normal"})

    # ------------------------------------------------------------ praca
    def _start_running(self, now: float, out: list) -> None:
        sd = to_duty([self.bench["bez_laptopa_a_na_wyjscie"]] * 3, self.calib, self.p)
        self.safe_duty = sd
        self._restart_pending = False
        self._send(out, now, {"safe_duty": [round(d, 4) for d in sd]})
        self._send(out, now, {"main": True})
        self.main_sent = True
        self.measure_from = now + LOOP_S
        self.building_a = None
        self._building_hist.clear()
        self.phase = "running"
        self.scene_base_t, self.scene_base_h = now, self.start_h
        self.note(now, f"safe_duty {', '.join(f'{d:.3f}' for d in sd)}; main switch on; scene clock "
                       f"{clock_text(self.scene_base_h)}")

    def held_building_a(self) -> float | None:
        """Budynek w stanie hold: pomiar sprzed ostatniego poprawnego raportu. Ostatni raport przed awarią
        może mieć w oknie 100 ms kawałek odłączonego czujnika (średnia „wiarygodna”, ale zaniżona), więc go
        pomijamy; jeden raport więcej opóźnienia nie zmienia przetrzymania o 2 s."""
        older = [b for t, b in self._building_hist if self.t_last_ok is not None and t < self.t_last_ok - 1e-6]
        return older[-1] if older else self.building_a

    def reading_state(self, now: float) -> str:
        if self.t_last_ok is not None and self.ok and now - self.t_last_ok <= STALE_S:
            return "normal"
        if self.t_last_ok is not None and now - self.t_last_ok <= self.hold_s:
            return "hold"
        return "safe"

    def compute(self, now: float) -> tuple[list[float], str, float]:
        """Wypełnienie, stan sterownika i przyjęty pobór budynku [A] dla bieżącej chwili."""
        state = self.reading_state(now)
        worst_a = g.worst_building_kw(self.p) / self.scale
        if state == "safe":
            assumed = safe_building_kw(self.p, self.profile, self.scene_h(now)) / self.scale
        else:   # normal: ostatni pomiar budynku; hold: przetrzymany; przed pierwszym pomiarem najgorszy przypadek
            measured = self.held_building_a() if state == "hold" else self.building_a
            assumed = worst_a if measured is None else measured
        if self.mode == "ctl":
            amps = ctl_amps(assumed, self.calib, self.p)
        else:
            amps = fixed_amps(self.mode, self.scene_h(now), self.calib, self.p)
            state = "normal"            # stałe podziały nie korzystają z pomiaru
        return to_duty(amps, self.calib, self.p), state, assumed

    def poll(self, now: float) -> list[str]:
        """Wywoływane często (co ok. 10 ms); co LOOP_S jeden obieg pętli. Zwraca linie do wysłania."""
        out: list[str] = []
        if now < self.next_loop:
            return out
        self.next_loop += LOOP_S
        if self.next_loop <= now:               # po dłuższej przerwie bez nadrabiania obiegów
            self.next_loop = now + LOOP_S

        if self.phase == "waiting":
            if self.msg is None:
                return out
            if self.fw_state == "tripped":
                if self.reset_requested:
                    self.reset_requested = False
                    self._send(out, now, {"reset": True})
                    self.note(now, "reset sent")
                return out
            if self.calib:
                self.note(now, "calibration loaded: " + ", ".join(f"{c:.3f} A" for c in self.calib))
                self._start_running(now, out)
            else:
                self._start_calibration(now, out)
            return out

        if self.phase == "calibration":
            if self._restart_pending:           # płytka wystartowała w trakcie kalibracji: od początku
                self._restart_pending = False
                self._start_calibration(now, out)
                return out
            if self.fw_state == "tripped" and self.reset_requested:
                self.reset_requested = False
                self._send(out, now, {"reset": True})
                self._start_calibration(now, out)
                return out
            self._calibration_poll(now, out)
            return out

        # running
        if self._restart_pending:
            self._restart_pending = False
            self._send(out, now, {"safe_duty": [round(d, 4) for d in self.safe_duty]})
            self._send(out, now, {"main": True})
            self.main_sent = True
            self.measure_from = now + LOOP_S
            self.building_a = None
            self._building_hist.clear()
        if self.reset_requested:
            self.reset_requested = False
            if self.fw_state == "tripped":
                self._send(out, now, {"reset": True})
                self._send(out, now, {"main": True})
                self.measure_from = now + LOOP_S
                self.building_a = None
                self._building_hist.clear()
                self.note(now, "reset sent, main switch on")
        duty, state, assumed = self.compute(now)
        if state != self.state:
            self.note(now, f"controller state {self.state} -> {state}")
            self.state = state
        self.duty, self.assumed_a = duty, assumed
        if not self.mute:
            self._send(out, now, {"duty": [round(d, 4) for d in duty], "state": state})
        self._log_row(now)
        return out

    # ------------------------------------------------------------ log
    def model_a(self) -> float | None:
        """Pobór przewidziany przez model stanowiska: biuro (+ warsztat) z params.json, gdy wyłącznik główny
        jest włączony, plus kalibracja_k × duty_k z raportu ESP32."""
        if self.msg is None or self.calib is None:
            return None
        main_on = self.main_sent and self.fw_state != "tripped"
        building = (self.bench["biuro_a"] + (self.bench["warsztat_a"] if self.workshop else 0.0)) if main_on else 0.0
        return building + sum(c * d for c, d in zip(self.calib, self.msg["duty"]))

    def _log_row(self, now: float) -> None:
        m = self.msg or {}
        rep = m.get("duty", [None] * 3)
        cur = [None if d is None else round(c * d, 4) for c, d in zip(self.calib, rep)]
        model = self.model_a()
        row = {
            "czas_s": round(now - self.t0, 3),
            "t_esp": m.get("t", ""),
            "zegar_sceny": clock_text(self.scene_h(now)),
            "tryb": self.mode,
            "stan": m.get("state", ""),
            "stan_sterownika": self.state,
            "ok": int(bool(m.get("ok"))),
            "i_a": m.get("i", ""),
            "budynek_a": "" if self.building_a is None else round(self.building_a, 4),
            "budynek_przyjety_a": "" if self.assumed_a is None else round(self.assumed_a, 4),
            "duty_1": rep[0], "duty_2": rep[1], "duty_3": rep[2],
            "prad_1_a": cur[0], "prad_2_a": cur[1], "prad_3_a": cur[2],
            "warsztat": int(self.workshop),
            "glowny": int(self.main_sent and self.fw_state != "tripped"),
            "model_a": "" if model is None else round(model, 4),
            "wyciszony": int(self.mute),
            "zdarzenie": "; ".join(self._pending_event),
        }
        self._pending_event = []
        self.history.append(row)
        if self._log:
            self._log.writerow(row)
            self._log_file.flush()

    def shutdown_lines(self) -> list[str]:
        """Na koniec: wszystkie wyjścia i wyłącznik główny wyłączone."""
        return [json.dumps({"duty": [0, 0, 0], "state": "normal"}, separators=(",", ":")),
                json.dumps({"main": False}, separators=(",", ":"))]

    def close(self) -> None:
        if self._log_file:
            self._log_file.close()
            self._log_file = None


# ---------------------------------------------------------------- łącza: ESP32 albo symulator

class SerialLink:
    """Prawdziwe ESP32 po USB CDC (pyserial)."""

    def __init__(self, port: str):
        try:
            import serial  # pyserial
        except ImportError:
            sys.exit("pyserial is missing: pip install pyserial")
        self.ser = serial.Serial()
        self.ser.port, self.ser.baudrate, self.ser.timeout = port, 115200, 0
        self.ser.dtr = False        # bez przełączania DTR/RTS przy otwarciu (natywny USB ESP32-C3)
        self.ser.rts = False
        self.ser.open()
        self.buf = b""
        self.name = port

    def read(self, now: float) -> list[str]:
        data = self.ser.read(self.ser.in_waiting or 1)
        if not data:
            return []
        self.buf += data
        *lines, self.buf = self.buf.split(b"\n")
        return [ln.decode(errors="replace").strip() for ln in lines]

    def write(self, line: str, now: float) -> None:
        self.ser.write((line + "\n").encode())

    def event(self, name: str, now: float) -> bool | None:
        return None                 # na prawdziwym stanowisku zdarzenia robi operator ręką

    def close(self) -> None:
        self.ser.close()


class SymLink:
    """Symulowane stanowisko w tym samym procesie (controller/symulator.py)."""

    def __init__(self, st: symulator.Stanowisko):
        self.st = st
        self.name = "simulator"

    def read(self, now: float) -> list[str]:
        return self.st.tick(now)

    def write(self, line: str, now: float) -> None:
        self.st.receive(line, now)

    def event(self, name: str, now: float) -> bool | None:
        return self.st.event(name, now)

    def close(self) -> None:
        pass


# ---------------------------------------------------------------- ekran i klawiatura

KEYS_HELP = ("1 ctl   2 s67   3 s10   4 zegar   w workshop   a sensor A unplug (sim)   m mute laptop\n"
             "r reset after TRIPPED   t restart scene clock   + / - clock speed   q quit")


def screen(ctl: Sterownik, link_name: str, now: float) -> str:
    m = ctl.msg or {}
    sc = ctl.scale
    lines = [f"GridLight Depot bench controller   [{link_name}]", ""]
    if ctl.phase != "running":
        lines.append(f"Phase: {ctl.phase}" + ("   (waiting for ESP32 data)" if ctl.msg is None else ""))
    fw = m.get("state", "-")
    banner = ""
    if fw == "tripped":
        banner = "*** TRIPPED: power guard switched everything off. Press r to reset. ***"
    elif fw == "fw_fallback":
        banner = "*** FW_FALLBACK: no command from the laptop, outputs at safe_duty, alarm LED blinking ***"
    elif ctl.state == "safe" and ctl.phase == "running" and ctl.mode == "ctl":
        banner = "*** SAFE MODE: sensor A reading lost, building taken from the hourly profile. ALARM ***"
    lines += [
        f"Scene clock {clock_text(ctl.scene_h(now))}  (x{ctl.speed:g})    Mode: {ctl.mode}  {MODE_TEXT[ctl.mode]}",
        f"Controller state: {ctl.state:7}  ESP32 state: {fw:12} Sensor A: {'ok' if m.get('ok') else 'NOT OK'}"
        + ("   LAPTOP MUTED" if ctl.mute else "")
        + (f"   ESP32 restarts: {ctl.esp_restarts}" if ctl.esp_restarts else ""),
    ]
    if banner:
        lines += ["", banner]
    i = m.get("i")
    lines.append("")
    if i is not None:
        lim = ctl.limit_a
        lines.append(f"Draw i        {i:7.3f} A  {i * sc:6.1f} kW    limit {lim:.2f} A, setpoint "
                     f"{ctl.bench['nastawa_a']:.2f} A" + ("   OVER LIMIT" if i > lim else ""))
    if ctl.building_a is not None:
        lines.append(f"Building      {ctl.building_a:7.3f} A  {ctl.building_a * sc:6.1f} kW   (measured: i - outputs)")
    if ctl.assumed_a is not None:
        lines.append(f"Building used {ctl.assumed_a:7.3f} A  {ctl.assumed_a * sc:6.1f} kW")
    model = ctl.model_a()
    if model is not None:
        lines.append(f"Model draw    {model:7.3f} A  {model * sc:6.1f} kW   (workshop {'on' if ctl.workshop else 'off'})")
    if ctl.calib:
        lines += ["", "Output   duty    current    power    calibration"]
        for k in range(3):
            d = m.get("duty", [0, 0, 0])[k]
            a = ctl.calib[k] * d
            lines.append(f"  {k + 1}     {d:5.3f}  {a:7.3f} A  {a * sc:5.1f} kW   {ctl.calib[k]:.3f} A at duty 1.0")
    lines += ["", "Events:"] + [f"  {e}" for e in ctl.events]
    lines += ["", KEYS_HELP]
    return "\n".join(lines)


class Keyboard:
    """Klawisze bez Entera (macOS, Linux). Bez terminala (np. w testach) nic nie robi."""

    def __init__(self):
        self.fd = sys.stdin.fileno() if sys.stdin.isatty() else None
        self.old = None
        if self.fd is not None:
            import termios
            import tty
            self.old = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)

    def get(self, timeout: float) -> str | None:
        if self.fd is None:
            time.sleep(timeout)
            return None
        import select
        r, _, _ = select.select([self.fd], [], [], timeout)
        return os.read(self.fd, 1).decode(errors="replace") if r else None

    def close(self) -> None:
        if self.old is not None:
            import termios
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)


def handle_key(ch: str, ctl: Sterownik, link, now: float) -> bool:
    """Zwraca False, gdy trzeba zakończyć."""
    if ch == "q":
        return False
    if ch in MODE_KEYS:
        ctl.set_mode(now, MODE_KEYS[ch])
    elif ch == "r":
        ctl.reset_requested = True
    elif ch == "w":
        state = link.event("warsztat", now)
        ctl.workshop = (not ctl.workshop) if state is None else state
        ctl.note(now, f"workshop {'on' if ctl.workshop else 'off'}"
                      + ("" if state is not None else " (operator flips the switch)"))
    elif ch == "a":
        state = link.event("czujnik_a", now)
        if state is None:
            ctl.note(now, "sensor A: unplug the OUT wire by hand on the real bench")
        else:
            ctl.note(now, "sensor A " + ("unplugged" if state else "plugged in"))
    elif ch == "m":
        ctl.mute = not ctl.mute
        ctl.note(now, "laptop muted (no duty commands)" if ctl.mute else "laptop sending again")
    elif ch == "t":
        ctl.restart_clock(now)
    elif ch in "+=":
        ctl.set_speed(now, ctl.speed * 2)
    elif ch == "-":
        ctl.set_speed(now, ctl.speed / 2)
    return True


# ---------------------------------------------------------------- uruchomienie

def scripted_event(name: str, ctl: Sterownik, link, now: float) -> None:
    state = link.event(name, now)
    if name == "warsztat" and state is not None:
        ctl.workshop = state
    ctl.note(now, f"event {name}: {state}")


def run_virtual(ctl: Sterownik, link: SymLink, seconds: float, events: list, dt: float = 0.01) -> None:
    """Czas wirtualny (tylko symulator): tak szybko, jak liczy procesor; tak samo jak w testach."""
    t = 0.0
    events = list(events)
    while t <= seconds:
        while events and t >= events[0][0]:
            scripted_event(events.pop(0)[1], ctl, link, t)
        for line in link.read(t):
            ctl.on_line(line, t)
        for cmd in ctl.poll(t):
            link.write(cmd, t)
        t = round(t + dt, 6)


def run_realtime(ctl: Sterownik, link, seconds: float | None, events: list, show: bool) -> None:
    kb = Keyboard() if show else None
    t_start = time.monotonic()
    next_draw = 0.0
    events = list(events)
    try:
        while True:
            now = time.monotonic()
            if seconds is not None and now - t_start > seconds:
                break
            while events and now - t_start >= events[0][0]:
                scripted_event(events.pop(0)[1], ctl, link, now)
            for line in link.read(now):
                ctl.on_line(line, now)
            for cmd in ctl.poll(now):
                link.write(cmd, now)
            if show and now >= next_draw:
                next_draw = now + 0.25
                sys.stdout.write("\x1b[H\x1b[2J" + screen(ctl, link.name, now) + "\n")
                sys.stdout.flush()
            ch = kb.get(0.01) if kb else (time.sleep(0.01) or None)
            if ch and not handle_key(ch, ctl, link, time.monotonic()):
                break
    except KeyboardInterrupt:
        pass
    finally:
        now = time.monotonic()
        for line in ctl.shutdown_lines():
            link.write(line, now)
        if kb:
            kb.close()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="GridLight Depot laptop controller for the 12 V bench.")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--port", help="serial port of the ESP32, on a Mac /dev/cu.usbmodem*")
    src.add_argument("--sym", action="store_true", help="use the simulated bench instead of the ESP32")
    ap.add_argument("--tryb", choices=MODES, default="ctl", help="start mode (default ctl)")
    ap.add_argument("--przyspieszenie", type=float, default=60.0,
                    help="scene clock speed: scene seconds per real second (default 60, 1 min = 1 h)")
    ap.add_argument("--warsztat", action="store_true",
                    help="the workshop switch is on at start (marker for the model in the log; key w toggles it)")
    ap.add_argument("--zegar-start", type=float,
                    help="scene clock at start, hour 0-24 (default: bus arrival, tydzien.przyjazd_h = 19)")
    ap.add_argument("--kalibracja", type=Path,
                    help=f"load channel calibration from this JSON file instead of measuring (saved to {CALIB_PATH.relative_to(ROOT)})")
    ap.add_argument("--log", type=Path, help="CSV log path (default logs/sterownik_<date>_<time>.csv)")
    ap.add_argument("--czas", type=float, help="stop after this many seconds")
    ap.add_argument("--zdarzenia", help="simulator scene events, seconds from start: '10:warsztat,25:warsztat,40:czujnik_a'")
    ap.add_argument("--szum-a", type=float, default=0.0, help="simulator sensor noise, standard deviation in A")
    ap.add_argument("--wirtualny", action="store_true", help="simulator only: run in virtual time, no screen")
    ap.add_argument("--bez-ekranu", action="store_true", help="no full-screen display and no keys")
    args = ap.parse_args(argv)

    p = g.load_params()
    calib = None
    if args.kalibracja:
        calib = json.loads(args.kalibracja.read_text(encoding="utf-8"))["kalibracja_a"]
    log_path = args.log or LOG_DIR / f"sterownik_{datetime.now():%Y%m%d_%H%M%S}.csv"
    events = symulator.parse_events(args.zdarzenia)
    if events and not args.sym:
        ap.error("--zdarzenia works with --sym only; on the real bench the operator makes the events")

    if args.wirtualny:
        if not args.sym or args.czas is None:
            ap.error("--wirtualny needs --sym and --czas")
        ctl = Sterownik(p, mode=args.tryb, speed=args.przyspieszenie, calib=calib, log_path=log_path,
                        start_h=args.zegar_start)
        link = SymLink(symulator.Stanowisko(p, noise_a=args.szum_a))
        run_virtual(ctl, link, args.czas, events)
    else:
        link = SymLink(symulator.Stanowisko(p, now=time.monotonic(), noise_a=args.szum_a)) if args.sym \
            else SerialLink(args.port)
        ctl = Sterownik(p, mode=args.tryb, speed=args.przyspieszenie, calib=calib, now=time.monotonic(),
                        log_path=log_path, start_h=args.zegar_start)
        if args.warsztat and not args.sym:
            ctl.workshop = True
        show = not args.bez_ekranu and sys.stdout.isatty()
        try:
            run_realtime(ctl, link, args.czas, events, show)
        finally:
            link.close()
    ctl.close()
    save_calib = ctl.calib_measured and not args.sym     # kalibracja z symulatora nie nadpisuje prawdziwej
    if save_calib:
        CALIB_PATH.parent.mkdir(parents=True, exist_ok=True)
        CALIB_PATH.write_text(json.dumps({"kalibracja_a": ctl.calib, "zrodlo": link.name,
                                          "kiedy": f"{datetime.now():%Y-%m-%d %H:%M}"}) + "\n", encoding="utf-8")
    last = ctl.history[-1] if ctl.history else {}
    print(f"Log: {log_path}  ({len(ctl.history)} rows)  last state: {last.get('stan', '-')}, "
          f"mode {ctl.mode}")
    if save_calib:
        print(f"Calibration saved to {CALIB_PATH} (reuse with --kalibracja {CALIB_PATH})")


if __name__ == "__main__":
    main()
