"""Testy sterownika na symulowanym stanowisku. Uruchom w katalogu controller/: pytest -q

Każde kryterium „gotowe” z docs/architektura.md, które dotyczy stanowiska, w czasie wirtualnym:
sterownik (sterownik.Sterownik) i udawane ESP32 (symulator.Stanowisko) wymieniają te same linie JSON
co po USB, krok 10 ms. Do tego: zgodność stałych firmware z data/params.json i z kontraktem (piny),
kolejność przy starcie, podział tylko przez sim.allocate, log CSV i wykres model kontra pomiar.
Ostatni test (port szeregowy przez pseudo-terminal) potrzebuje pyserial; bez niego jest pomijany.
"""
import csv
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "sim"))
sys.path.insert(0, str(HERE))

import gridlight_sim as g  # noqa: E402
import sterownik as s  # noqa: E402
import symulator as sym  # noqa: E402
import wykres  # noqa: E402

P = g.load_params()
B = g.bench_values(P)
ST = P["stanowisko"]
SCALE = ST["skala_kw_na_amper"]
LIMIT_A = ST["limit_a"]
FIRMWARE = (ROOT / "firmware" / "gridlight" / "gridlight.ino").read_text(encoding="utf-8")
DT = 0.01


class Bench:
    """Sterownik i symulowane ESP32 w czasie wirtualnym."""

    def __init__(self, mode="ctl", start_h=None, speed=60.0, calib=None, noise_a=0.0, log_path=None):
        self.st = sym.Stanowisko(P, now=0.0, noise_a=noise_a)
        self.ctl = s.Sterownik(P, mode=mode, speed=speed, calib=calib, now=0.0, start_h=start_h,
                               log_path=log_path)
        self.link = s.SymLink(self.st)
        self.t = 0.0
        self.trace = []          # (t, prąd prawdziwy, stan ESP32, stan sterownika)

    def run(self, seconds):
        end = self.t + seconds
        while self.t < end - 1e-9:
            self.t = round(self.t + DT, 6)
            for line in self.link.read(self.t):
                self.ctl.on_line(line, self.t)
            for cmd in self.ctl.poll(self.t):
                self.link.write(cmd, self.t)
            self.trace.append((self.t, self.st.true_current_a(), self.st.state(), self.ctl.state))
        return self

    def until_running(self, extra=3.0):
        while self.ctl.phase != "running":
            self.run(0.1)
            assert self.t < 30, "calibration did not finish"
        return self.run(extra)

    def event(self, name, on=None, at=None):
        state = self.st.event(name, self.t if at is None else at, on)   # at: chwila między krokami DT
        if name == "warsztat":
            self.ctl.workshop = state
        return state

    def since(self, t0):
        return [x for x in self.trace if x[0] >= t0]


# ---------------------------------------------------------------- firmware: stałe i piny

def ino_const(name):
    m = re.search(rf"\b{name}\s*=\s*([-\d.]+f?)\s*(?:/\s*([\d.]+f?))?\s*;", FIRMWARE)
    assert m, name
    val = float(m.group(1).rstrip("f"))
    return val / float(m.group(2).rstrip("f")) if m.group(2) else val


def test_firmware_constants_match_params():
    assert ino_const("LIMIT_A") == ST["limit_a"]
    assert ino_const("TRIP_AFTER_MS") == ST["wylaczenie_po_s"] * 1000
    assert ino_const("BLINK_HZ") == ST["miganie_diody_hz"]


def test_firmware_and_simulator_share_protocol_constants():
    assert ino_const("REPORT_MS") / 1000 == sym.REPORT_S
    assert ino_const("WATCHDOG_MS") / 1000 == sym.WATCHDOG_S
    assert ino_const("SENSOR_OK_MIN_A") == sym.SENSOR_OK_MIN_A
    assert ino_const("SENSOR_OK_MAX_A") == sym.SENSOR_OK_MAX_A
    assert ino_const("ZERO_NOMINAL_MV") == sym.ZERO_MV
    assert ino_const("MV_PER_A") == sym.MV_PER_A
    assert (1 << int(ino_const("PWM_BITS"))) - 1 == sym.PWM_MAX
    assert ino_const("PWM_HZ") == 5000
    assert -14 < sym.DISCONNECTED_A < -13          # „ok. −13 A” z docs/architektura.md


def test_firmware_pins_match_architecture():
    doc = (ROOT / "docs" / "architektura.md").read_text(encoding="utf-8")
    rows = dict((name.strip(), int(pin)) for name, pin in re.findall(r"^\| ([^|]+) \| (\d+) \|$", doc, re.M))
    expected = {
        "PIN_ACS_A": next(v for k, v in rows.items() if k.startswith("ACS712 A")),
        "PIN_ACS_B": next(v for k, v in rows.items() if k.startswith("ACS712 B")),
        "PIN_ALARM": next(v for k, v in rows.items() if k.startswith("Dioda alarmu")),
        "PIN_MAIN": next(v for k, v in rows.items() if k.startswith("Wyłącznik główny")),
        "PIN_RGB": next(v for k, v in rows.items() if "RGB" in k),
    }
    assert expected == {"PIN_ACS_A": 0, "PIN_ACS_B": 1, "PIN_ALARM": 6, "PIN_MAIN": 7, "PIN_RGB": 10}
    for name, pin in expected.items():
        assert ino_const(name) == pin, name
    pwm = [rows[f"PWM wyjście {k} (autobus {k})"] for k in (1, 2, 3)]
    m = re.search(r"PIN_PWM\[3\]\s*=\s*\{([^}]*)\}", FIRMWARE)
    assert [int(x) for x in m.group(1).split(",")] == pwm == [3, 4, 5]
    used = set(re.findall(r"const int PIN_\w+(?:\[3\])?\s*=\s*\{?([\d, ]+)\}?;", FIRMWARE))
    pins = {int(x) for group in used for x in group.split(",")}
    assert not pins & {2, 8, 9}


def test_firmware_message_format_matches_simulator():
    fmt = re.search(r'"(\{\\"t\\".*?)\\n"', FIRMWARE).group(1).replace('\\"', '"')
    line = (fmt.replace("%lu", "1234").replace("%.3f", "0.500").replace("%s", "true", 1).replace("%s", "normal"))
    msg = json.loads(line)
    assert list(msg) == ["t", "i", "ok", "duty", "state"]
    st = sym.Stanowisko(P)
    sim_msg = json.loads(st.tick(0.1)[0])
    assert list(sim_msg) == list(msg)


# ---------------------------------------------------------------- symulowane ESP32: maszyna stanów

def test_simulator_main_switch_off_until_command_and_guard_from_any_state():
    st = sym.Stanowisko(P)
    st.workshop = True
    st.receive('{"duty":[1,0,0],"state":"normal"}', 0.0)
    assert not st.main_on and st.true_current_a() == pytest.approx(B["wyjscie_maks_a"], abs=1e-3)
    st.receive('{"main":true}', 0.0)
    st.receive('{"duty":[1,1,1],"state":"safe"}', 0.0)
    assert st.true_current_a() > LIMIT_A
    msgs = st.tick(0.95)
    assert json.loads(msgs[-1])["state"] == "safe"            # ponad limit krócej niż 1 s: jeszcze nic
    msgs = st.tick(1.3)
    assert json.loads(msgs[-1])["state"] == "tripped"
    assert st.true_current_a() == 0 and st.alarm_led(1.3) and st.alarm_led(1.8)


def test_simulator_ignores_duty_and_main_when_tripped_and_resets_like_after_start():
    st = sym.Stanowisko(P)
    st.receive('{"main":true}', 0)
    st.receive('{"duty":[1,1,1],"state":"normal"}', 0)
    st.tick(2.0)
    assert st.tripped
    st.receive('{"duty":[0.1,0.1,0.1],"state":"normal"}', 2.0)
    st.receive('{"main":true}', 2.0)
    assert st.applied == [0, 0, 0] and not st.main_on
    st.receive('{"reset":true}', 2.1)
    assert st.state() == "normal" and not st.main_on and st.applied == [0, 0, 0] and not st.alarm_led(2.1)


def test_simulator_fallback_without_safe_duty_means_outputs_off():
    st = sym.Stanowisko(P)
    st.receive('{"duty":[0.2,0.2,0.2],"state":"normal"}', 0)
    st.tick(3.2)
    assert st.state() == "fw_fallback" and st.applied == [0, 0, 0]


# ---------------------------------------------------------------- kolejność przy starcie

def test_startup_order_calibration_then_safe_duty_then_main():
    b = Bench().until_running(1.0)
    sent = [json.loads(line) for _, line in b.ctl.sent]
    assert sent[0] == {"main": False}
    i_safe = next(i for i, m in enumerate(sent) if "safe_duty" in m)
    i_main = next(i for i, m in enumerate(sent) if m.get("main") is True)
    assert i_safe < i_main
    cal_duty = [m["duty"] for m in sent[:i_safe] if "duty" in m]
    for k in range(3):                                         # każdy kanał po kolei na duty 1,0
        assert [1.0 if j == k else 0.0 for j in range(3)] in cal_duty
    assert all(m.get("main") is not True for m in sent[:i_safe])
    assert all(m.get("state") in ("normal", "hold", "safe") for m in sent if "duty" in m)
    # kalibracja trafia w model taśm symulatora; safe_duty = 0,15 A / kalibracja_k (sim.bench_values)
    assert b.ctl.calib == pytest.approx([B["wyjscie_maks_a"]] * 3, abs=0.003)
    expected = [B["bez_laptopa_a_na_wyjscie"] / c for c in b.ctl.calib]
    assert sent[i_safe]["safe_duty"] == pytest.approx(expected, abs=1e-3)


def test_loaded_calibration_skips_measuring():
    b = Bench(calib=[0.36, 0.35, 0.37])
    b.run(1.0)
    sent = [json.loads(line) for _, line in b.ctl.sent]
    assert sent[0]["safe_duty"] == pytest.approx([B["bez_laptopa_a_na_wyjscie"] / c for c in (0.36, 0.35, 0.37)],
                                                 abs=1e-3)
    assert sent[1] == {"main": True}


# ---------------------------------------------------------------- kryteria „gotowe”

def test_holds_setpoint_without_workshop():
    b = Bench().until_running(5.0)
    i_true = b.trace[-1][1]
    assert i_true == pytest.approx(B["nastawa_a"], abs=0.005)
    assert b.ctl.state == "normal" and b.st.state() == "normal"


def test_workshop_on_back_under_limit_in_less_than_one_second():
    b = Bench().until_running(3.0)
    t_on = b.t
    b.event("warsztat", True)
    b.run(5.0)
    after = b.since(t_on)
    over = [t for t, i, _, _ in after if i > LIMIT_A + 1e-9]
    assert over, "the workshop step should push the draw over the limit for a moment"
    assert max(over) - t_on < 1.0
    assert all(fw != "tripped" for _, _, fw, _ in after)
    assert after[-1][1] == pytest.approx(B["nastawa_a"], abs=0.005)
    # i z powrotem po wyłączeniu warsztatu: sterownik oddaje moc pojazdom
    b.event("warsztat", False)
    b.run(3.0)
    assert b.trace[-1][1] == pytest.approx(B["nastawa_a"], abs=0.005)


def test_sensor_a_unplugged_safe_within_3_s_and_guard_still_trips():
    # 22:00 na zegarze sceny: profil zakłada samo biuro (+ margines), więc warsztat o tej porze przeciąża
    b = Bench(start_h=22, speed=1.0).until_running(3.0)
    t_off = b.t
    b.event("czujnik_a")
    b.run(4.0)
    states = b.since(t_off)
    t_safe = next(t for t, _, _, c in states if c == "safe")
    assert t_safe - t_off < 3.0
    assert any(c == "hold" for _, _, _, c in states)          # najpierw przetrzymanie odczytu
    assert b.ctl.msg["ok"] is False and b.ctl.msg["i"] < -13
    assumed_kw = s.safe_building_kw(P, s.load_profile(), 22.0)
    assert b.ctl.assumed_a == pytest.approx(assumed_kw / SCALE)
    assert b.st.state() == "safe"                              # ESP32 powtarza stan laptopa

    t_ws = b.t
    b.event("warsztat", True)                                  # pobór ponad 1,0 A, czujnik A nic nie widzi
    b.run(3.0)
    tripped = [t for t, _, fw, _ in b.since(t_ws) if fw == "tripped"]
    assert tripped, "power guard on sensor B must still trip"
    assert 1.0 < tripped[0] - t_ws <= 1.25
    assert b.trace[-1][1] == 0.0


@pytest.mark.parametrize("before_report", [0.050, 0.010, 0.004, 0.003, 0.002, 0.001])
def test_sensor_a_unplugged_mid_window_does_not_trip(before_report):
    # Odłączenie tuż przed raportem: średnia z okna 100 ms wychodzi w zakresie „ok”, ale zaniżona
    # (np. 0,97 × 0,95 A + 0,03 × (−13,5 A) = 0,52 A). Hold nie może przetrzymać takiego pomiaru budynku.
    b = Bench(start_h=22, speed=1.0).until_running(3.0)
    report = (round(b.t / sym.REPORT_S) + 2) * sym.REPORT_S    # raport ESP32 w niedalekiej przyszłości
    b.run(round(report - DT - b.t, 6))                         # krok przed raportem
    b.event("czujnik_a", at=report - before_report)
    b.run(6.0)
    assert b.st.state() == "safe"
    assert all(fw != "tripped" for _, _, fw, _ in b.trace)
    over = [t for t, i, _, _ in b.trace if i > LIMIT_A + 1e-9]
    assert not over or max(over) - min(over) < 0.5


def test_short_sensor_gap_is_held_not_safe():
    b = Bench().until_running(3.0)
    t0 = b.t
    b.event("czujnik_a")
    b.run(1.0)
    b.event("czujnik_a")
    b.run(2.0)
    states = {c for _, _, _, c in b.since(t0)}
    assert "hold" in states and "safe" not in states
    assert b.ctl.state == "normal"


def test_laptop_silent_3_s_fw_fallback_with_safe_duty():
    b = Bench().until_running(3.0)
    safe_duty = next(json.loads(line)["safe_duty"] for _, line in b.ctl.sent if "safe_duty" in line)
    last_cmd = b.ctl.sent[-1][0]
    b.ctl.mute = True
    b.run(4.0)
    t_fb = next(t for t, _, fw, _ in b.trace if t > last_cmd and fw == "fw_fallback")
    assert 3.0 < t_fb - last_cmd <= 3.0 + sym.REPORT_S + DT
    assert b.st.applied == pytest.approx(safe_duty, abs=1e-3)
    assert b.ctl.msg["state"] == "fw_fallback"
    out_a = sum(c * d for c, d in zip(b.st.calib_a, b.st.applied))
    assert out_a == pytest.approx(3 * B["bez_laptopa_a_na_wyjscie"], abs=0.003)
    blink = {b.st.alarm_led(b.t + k * 0.1) for k in range(10)}
    assert blink == {True, False}                              # dioda miga, nie świeci ciągle
    b.ctl.mute = False
    b.run(1.0)
    assert b.st.state() == "normal" and not b.st.alarm_led(b.t)


def test_laptop_silent_event_in_simulator_same_result():
    b = Bench().until_running(3.0)
    b.event("laptop", True)
    b.run(3.5)
    assert b.st.state() == "fw_fallback"
    b.event("laptop", False)
    b.run(1.0)
    assert b.st.state() == "normal"


@pytest.mark.parametrize("mode, trips", [("s10", True), ("ctl", False), ("s67", False)])
def test_workshop_trips_s10_but_not_ctl(mode, trips):
    b = Bench(mode=mode).until_running(3.0)
    b.event("warsztat", True)
    b.run(10.0)
    assert (b.st.state() == "tripped") is trips
    if not trips:
        assert max(i for _, i, _, _ in b.since(b.t - 5.0)) <= LIMIT_A


def test_s10_and_s67_currents_come_from_fixed_split():
    for mode in ("s10", "s67"):
        b = Bench(mode=mode).until_running(3.0)
        each = g.fixed_split_kw(mode, 0.0, P) / SCALE
        currents = [c * d for c, d in zip(b.st.calib_a, b.st.applied)]
        assert currents == pytest.approx([each] * 3, abs=0.002)


def test_reset_after_trip_only_on_operator_key():
    b = Bench(mode="s10").until_running(2.0)
    b.event("warsztat", True)
    b.run(5.0)
    assert b.st.state() == "tripped"
    b.run(10.0)                                                # bez operatora nic się nie dzieje
    assert b.st.state() == "tripped"
    assert not any('"reset"' in line for _, line in b.ctl.sent)
    b.ctl.set_mode(b.t, "ctl")
    b.ctl.reset_requested = True
    b.run(5.0)
    sent = [json.loads(line) for t, line in b.ctl.sent if '"reset"' in line or '"main"' in line]
    assert sent[-2:] == [{"reset": True}, {"main": True}]
    assert b.st.state() == "normal" and b.st.main_on
    t_reset = next(t for t, line in b.ctl.sent if '"reset"' in line)
    assert max(i for t, i, _, _ in b.trace if t > t_reset) <= LIMIT_A + 1e-9  # po resecie bez przeciążenia
    assert b.trace[-1][1] == pytest.approx(B["nastawa_a"], abs=0.005)


def test_esp32_restart_is_detected_and_main_and_safe_duty_sent_again():
    # Na stanowisku 9.12: płytka wystartowała od nowa przy przełączaniu warsztatu, wyłącznik główny
    # został wyłączony, a sterownik tego nie zauważył. Teraz pole t, które się cofa, oznacza restart.
    b = Bench().until_running(3.0)
    b.event("warsztat", True)
    b.run(2.0)
    b.st.reboot(b.t)
    assert not b.st.main_on and not b.st.have_safe_duty
    b.run(2.0)
    assert b.ctl.esp_restarts == 1
    assert b.st.main_on and b.st.have_safe_duty
    assert b.st.safe_duty == pytest.approx(b.ctl.safe_duty, abs=1e-3)
    assert b.trace[-1][1] == pytest.approx(B["nastawa_a"], abs=0.005)
    assert max(i for t, i, _, _ in b.trace if t > b.t - 1.5) <= LIMIT_A


def test_esp32_restart_during_calibration_starts_calibration_again():
    b = Bench()
    b.run(3.0)
    assert b.ctl.phase == "calibration"
    b.st.reboot(b.t)
    b.until_running(1.0)
    assert b.ctl.calib == pytest.approx([B["wyjscie_maks_a"]] * 3, abs=0.003)
    assert b.st.main_on


# ---------------------------------------------------------------- podział tylko przez sim.allocate

def test_loop_duty_matches_sim_allocate():
    b = Bench().until_running(2.0)
    b.event("warsztat", True)
    b.run(2.0)
    b.event("warsztat", False)
    b.run(2.0)
    rows = [r for r in b.ctl.history if r["stan_sterownika"] == "normal" and r["budynek_przyjety_a"] != ""]
    sent = [json.loads(line) for _, line in b.ctl.sent if '"duty"' in line and "safe_duty" not in line]
    checked = 0
    for row, cmd in zip(rows[-len(sent):], sent[-len(rows):]):
        amps = g.allocate(B["nastawa_a"], row["budynek_przyjety_a"], [True] * 3, B["wyjscie_maks_a"])
        expected = [a / c for a, c in zip(amps, b.ctl.calib)]
        assert sum(a for a in amps) <= ST["maks_suma_wyjsc_a"] + 1e-9
        assert cmd["duty"] == pytest.approx(expected, abs=2e-4)
        checked += 1
    assert checked > 20


@pytest.mark.parametrize("building_a", [-0.1, 0.0, 0.125, 0.3, 0.5, 0.9, 1.2])
@pytest.mark.parametrize("calib", [[0.75, 0.75, 0.75], [0.36, 0.35, 0.37], [0.3, 0.0, 0.3]])
def test_duty_is_allocate_over_calibration_clipped(building_a, calib):
    duty = s.to_duty(s.ctl_amps(building_a, calib, P), calib, P)
    needs = [c >= s.CAL_MIN_A for c in calib]
    amps = g.allocate(B["nastawa_a"], building_a, needs, B["wyjscie_maks_a"])
    raw = [min(1.0, a / c) if c >= s.CAL_MIN_A else 0.0 for a, c in zip(amps, calib)]
    total = sum(c * d for c, d in zip(calib, raw))
    cap = ST["maks_suma_wyjsc_a"]
    expected = [d * min(1.0, cap / total) if total else 0.0 for d in raw]
    assert duty == pytest.approx(expected)
    assert all(0 <= d <= 1 for d in duty)
    assert sum(c * d for c, d in zip(calib, duty)) <= cap + 1e-9


def test_safe_profile_matches_core_in_charging_hours():
    profile = s.load_profile()
    assert profile["margines_kw"] == P["sterownik"]["margines_bezpieczny_kw"]
    checked = 0
    for hour in range(24):
        t = g.window_time(hour, P)
        if t is None:
            continue
        core = g.safe_building_kw(P["sterownik"]["tryb_bezpieczny"], P, t, 1.0, P["zajezdnia"]["budynek_bazowy_kw"])
        assert s.safe_building_kw(P, profile, hour) == core, hour
        checked += 1
    assert checked == P["zajezdnia"]["okno_noc_i_poludnie_h"]
    no_history = dict(profile, kw=[None] * 24)
    assert s.safe_building_kw(P, no_history, 22) == g.worst_building_kw(P)


# ---------------------------------------------------------------- log i wykres

def test_csv_log_and_model_vs_measurement(tmp_path):
    log = tmp_path / "run.csv"
    b = Bench(log_path=log).until_running(3.0)
    b.event("warsztat", True)
    b.run(4.0)
    b.event("warsztat", False)
    b.run(3.0)
    b.ctl.close()
    with open(log, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == s.CSV_COLUMNS
    for col in ("czas_s", "zegar_sceny", "i_a", "budynek_a", "duty_1", "prad_1_a", "tryb", "stan"):
        assert rows[-1][col] != "", col
    assert rows[0]["zegar_sceny"] == "19:00"
    result = wykres.analyse(wykres.read_log(log), P)
    assert result["n"] > 30
    assert result["mae_a"] < 0.01                      # symulator to dokładnie model, różnica tylko w przejściach
    assert result["mae_kw"] == pytest.approx(result["mae_a"] * SCALE)
    svg = wykres.svg(wykres.read_log(log), result, P, "test")
    assert svg.startswith("<svg") and "MAE" in svg


def test_noise_shows_up_as_model_error(tmp_path):
    log = tmp_path / "noisy.csv"
    b = Bench(noise_a=0.02, log_path=log).until_running(8.0)
    b.ctl.close()
    result = wykres.analyse(wykres.read_log(log), P)
    assert 0.005 < result["mae_a"] < 0.04
    assert b.st.state() == "normal"


def test_virtual_run_from_command_line(tmp_path):
    log = tmp_path / "cli.csv"
    s.main(["--sym", "--wirtualny", "--czas", "20", "--zdarzenia", "10:warsztat,15:warsztat", "--log", str(log)])
    rows = list(csv.DictReader(open(log, encoding="utf-8")))
    assert any("workshop" in r["zdarzenie"] or "warsztat" in r["zdarzenie"] for r in rows)
    assert all(r["stan"] != "tripped" for r in rows)


# ---------------------------------------------------------------- port szeregowy (pyserial) bez płytki

def test_serial_path_through_pseudo_terminal(tmp_path):
    pytest.importorskip("serial")
    proc = subprocess.Popen([sys.executable, str(HERE / "symulator.py"), "--pty"], stdout=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, text=True)
    try:
        first = proc.stdout.readline()
        port = first.strip().split(" on ")[-1]
        assert port.startswith("/dev/")
        log = tmp_path / "pty.csv"
        t0 = time.monotonic()
        s.main(["--port", port, "--czas", "9", "--bez-ekranu", "--log", str(log), "--kalibracja",
                str(write_calib(tmp_path))])
        assert time.monotonic() - t0 < 15
        rows = list(csv.DictReader(open(log, encoding="utf-8")))
        assert rows and rows[-1]["stan"] == "normal"
        assert float(rows[-1]["i_a"]) == pytest.approx(B["nastawa_a"], abs=0.01)
    finally:
        proc.terminate()
        proc.wait(5)


def write_calib(tmp_path):
    path = tmp_path / "kal.json"
    path.write_text(json.dumps({"kalibracja_a": [B["wyjscie_maks_a"]] * 3}))
    return path
