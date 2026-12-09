"""Symulowane stanowisko 12 V: udaje ESP32 z firmware/gridlight/gridlight.ino.

Ten sam protokół JSON (docs/architektura.md, „Protokół USB”) i ta sama maszyna stanów co firmware:
watchdog 3 s → fw_fallback z safe_duty, strażnik mocy z czujnika B (ponad limit dłużej niż 1 s → tripped),
wyłącznik główny wyłączony do {"main":true}, wyjście z tripped tylko przez {"reset":true}.

Prąd liczy model taśm:
  pobór = Σ kalibracja_k × duty_k + (wyłącznik główny ? biuro + (warsztat ? warsztat : 0) : 0)
Kalibracja kanałów to bench_values()["wyjscie_maks_a"] (wyjście ładowarki 30 kW w skali stanowiska),
biuro i warsztat to bench_values()["biuro_a"] i ["warsztat_a"], wszystko z data/params.json.

Zdarzenia sceny (klawisze albo argument --zdarzenia): warsztat włączony / wyłączony, odłączony przewód OUT
czujnika A (odczyt ok. −13 A, czujnik B mierzy dalej), laptop milczy (komendy nie docierają).

Czas podaje wywołujący (argument now w sekundach), więc ten sam kod działa w czasie rzeczywistym
(sterownik --sym, tryb --pty) i w czasie wirtualnym w testach.

Uruchom osobno jako udawany port szeregowy (do sprawdzenia ścieżki pyserial bez płytki):
  python controller/symulator.py --pty            # wypisze ścieżkę portu, potem: sterownik.py --port <ścieżka>
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sim"))
import gridlight_sim as g  # noqa: E402

# --- Stałe protokołu i czujnika: docs/architektura.md (to samo co w gridlight.ino) ---
REPORT_S = 0.1                  # ESP32 → laptop 10 razy na sekundę
WATCHDOG_S = 3.0                # brak komendy duty przez 3 s → fw_fallback
SENSOR_OK_MIN_A = -0.2          # pole "ok": średnia z czujnika A w zakresie −0,2…1,6 A
SENSOR_OK_MAX_A = 1.6
ZERO_MV = 1250.0                # zero ACS712 po dzielniku 10k/10k
MV_PER_A = 185.0 / 2.0          # 185 mV/A, po dzielniku połowa
PWM_MAX = (1 << 10) - 1         # PWM 10 bit
DISCONNECTED_A = -ZERO_MV / MV_PER_A   # odłączony OUT: dzielnik ściąga wejście do 0 V, ok. −13,5 A
LAPTOP_STATES = ("normal", "hold", "safe")

EVENTS = ("warsztat", "czujnik_a", "laptop")   # przełączane zdarzenia sceny


class Stanowisko:
    """Model ESP32 i taśm. receive() przyjmuje linię komendy, tick() zwraca wiadomości co 100 ms."""

    def __init__(self, p: dict | None = None, now: float = 0.0, noise_a: float = 0.0,
                 calib_a: list[float] | None = None, seed: int = 0):
        self.p = p or g.load_params()
        s, b = self.p["stanowisko"], g.bench_values(self.p)
        self.limit_a = s["limit_a"]
        self.trip_after_s = s["wylaczenie_po_s"]
        self.blink_hz = s["miganie_diody_hz"]
        self.office_a, self.workshop_a = b["biuro_a"], b["warsztat_a"]
        self.calib_a = list(calib_a) if calib_a else [b["wyjscie_maks_a"]] * 3
        self.noise_a = noise_a
        self.rng = random.Random(seed)
        self.t0 = now

        # stan firmware (nazwy jak w gridlight.ino)
        self.duty = [0.0] * 3
        self.safe_duty = [0.0] * 3
        self.have_safe_duty = False
        self.applied = [0.0] * 3
        self.main_cmd = False
        self.tripped = False
        self.fallback = False
        self.laptop_state = "normal"
        self.last_duty = now
        self.over = False
        self.over_since = 0.0
        self.next_report = now + REPORT_S

        # sceny
        self.workshop = False
        self.sensor_a_connected = True
        self.laptop_silent = False

        # średnie z okna 100 ms (całka prądu prawdziwego od ostatniego raportu)
        self._acc_t = now
        self._acc_q = 0.0          # całka prądu prawdziwego (czujnik B)
        self._acc_qa = 0.0         # całka odczytu czujnika A (odłączony przewód OUT: ok. −13,5 A)
        self._acc_dt = 0.0

    # ------------------------------------------------------------ model prądu
    def true_current_a(self) -> float:
        out = sum(c * d for c, d in zip(self.calib_a, self.applied))
        main_on = self.main_cmd and not self.tripped
        building = (self.office_a + (self.workshop_a if self.workshop else 0.0)) if main_on else 0.0
        return out + building

    def _integrate(self, now: float) -> None:
        dt = max(0.0, now - self._acc_t)
        i = self.true_current_a()
        self._acc_q += i * dt
        self._acc_qa += (i if self.sensor_a_connected else DISCONNECTED_A) * dt
        self._acc_dt += dt
        self._acc_t = now

    # ------------------------------------------------------------ wyjścia
    def _apply(self, now: float) -> None:
        self._integrate(now)
        for k in range(3):
            if self.tripped:
                d = 0.0
            elif self.fallback:
                d = self.safe_duty[k] if self.have_safe_duty else 0.0
            else:
                d = self.duty[k]
            d = min(1.0, max(0.0, d))
            self.applied[k] = round(d * PWM_MAX) / PWM_MAX

    @property
    def main_on(self) -> bool:
        return self.main_cmd and not self.tripped

    def state(self) -> str:
        if self.tripped:
            return "tripped"
        if self.fallback:
            return "fw_fallback"
        return self.laptop_state

    def alarm_led(self, now: float) -> bool:
        if self.tripped:
            return True
        if self.fallback:
            half = 0.5 / self.blink_hz
            return int((now - self.t0) / half) % 2 == 0
        return False

    def reboot(self, now: float) -> None:
        """Restart płytki (np. zakłócenie): stan jak po włączeniu zasilania, t liczone od nowa."""
        self._integrate(now)
        self.t0 = now
        self.duty = [0.0] * 3
        self.safe_duty, self.have_safe_duty = [0.0] * 3, False
        self.main_cmd = self.tripped = self.fallback = self.over = False
        self.laptop_state = "normal"
        self.last_duty = now
        self.next_report = now + REPORT_S
        self._apply(now)

    # ------------------------------------------------------------ zdarzenia sceny
    def event(self, name: str, now: float, on: bool | None = None) -> bool:
        """Przełącza zdarzenie sceny (albo ustawia, gdy podano on). Zwraca nowy stan."""
        self._integrate(now)
        attr = {"warsztat": "workshop", "czujnik_a": "sensor_a_connected", "laptop": "laptop_silent"}[name]
        current = getattr(self, attr)
        if name == "czujnik_a":            # zdarzenie = odłączenie, czyli odwrotność „podłączony”
            new = (not current) if on is None else (not on)
            setattr(self, attr, new)
            return not new
        new = (not current) if on is None else on
        setattr(self, attr, new)
        return new

    # ------------------------------------------------------------ komendy
    def receive(self, line: str, now: float) -> None:
        if self.laptop_silent:
            return
        try:
            msg = json.loads(line)
        except (ValueError, TypeError):
            return
        if not isinstance(msg, dict):
            return
        if msg.get("reset") is True and self.tripped:
            self._integrate(now)
            self.tripped = self.fallback = self.over = False
            self.duty = [0.0] * 3
            self.main_cmd = False
            self.laptop_state = "normal"
            self.last_duty = now
            self._apply(now)
            return
        sd = _array3(msg.get("safe_duty"))
        if sd is not None:
            self.safe_duty, self.have_safe_duty = sd, True
        if not self.tripped:
            d = _array3(msg.get("duty"))
            if d is not None:
                self.duty = d
                self.last_duty = now
                self.fallback = False
                if msg.get("state") in LAPTOP_STATES:
                    self.laptop_state = msg["state"]
            if isinstance(msg.get("main"), bool):
                self._integrate(now)
                self.main_cmd = msg["main"]
        self._apply(now)

    # ------------------------------------------------------------ czas
    def tick(self, now: float) -> list[str]:
        """Przesuwa model do chwili now; zwraca wiadomości, które ESP32 wysłałby w tym czasie."""
        out = []
        while now >= self.next_report:
            t = self.next_report
            if not self.tripped and not self.fallback and t - self.last_duty > WATCHDOG_S:
                self.fallback = True
                self._apply(t)
            out.append(self._report(t))
            self.next_report += REPORT_S
        return out

    def _report(self, t: float) -> str:
        self._integrate(t)
        if self._acc_dt > 0:        # średnia z okna 100 ms, jak w firmware (także okno z odłączeniem w środku)
            mean, mean_a = self._acc_q / self._acc_dt, self._acc_qa / self._acc_dt
        else:
            mean = mean_a = self.true_current_a()
        self._acc_q = self._acc_qa = self._acc_dt = 0.0
        i_b = mean + (self.rng.gauss(0, self.noise_a) if self.noise_a else 0.0)
        i_a = mean_a + (self.rng.gauss(0, self.noise_a) if self.noise_a and self.sensor_a_connected else 0.0)
        self._guard(i_b, t)
        ok = SENSOR_OK_MIN_A <= i_a <= SENSOR_OK_MAX_A
        d = self.applied
        ms = int(round((t - self.t0) * 1000))
        return (f'{{"t":{ms},"i":{i_a:.3f},"ok":{"true" if ok else "false"},'
                f'"duty":[{d[0]:.3f},{d[1]:.3f},{d[2]:.3f}],"state":"{self.state()}"}}')

    def _guard(self, i_b: float, t: float) -> None:
        # jak guard() w gridlight.ino: czujnik B ponad limit (albo niewiarygodny) dłużej niż 1 s → tripped
        if self.tripped:
            return
        bad = i_b > self.limit_a or i_b < SENSOR_OK_MIN_A
        if not bad:
            self.over = False
            return
        if not self.over:
            self.over, self.over_since = True, t
            return
        if t - self.over_since > self.trip_after_s + 1e-9:
            self._integrate(t)
            self.tripped, self.fallback = True, False
            self._apply(t)


def _array3(v) -> list[float] | None:
    if not isinstance(v, list) or len(v) != 3:
        return None
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and x == x for x in v):
        return None
    return [min(1.0, max(0.0, float(x))) for x in v]


def parse_events(text: str | None) -> list[tuple[float, str]]:
    """'5:warsztat,15:czujnik_a,30:laptop' → [(5.0, 'warsztat'), ...]; każde zdarzenie przełącza stan."""
    out = []
    for part in (text or "").split(","):
        part = part.strip()
        if not part:
            continue
        t, name = part.split(":")
        if name not in EVENTS:
            raise ValueError(f"unknown event {name!r}, use one of {', '.join(EVENTS)}")
        out.append((float(t), name))
    return sorted(out)


# ---------------------------------------------------------------- uruchomienie jako udawany port

def run_pty(args) -> None:
    import select
    import termios
    import tty

    master, slave = os.openpty()
    tty.setraw(slave)                       # bez echa i bez zamiany znaków końca linii, jak port USB
    os.set_blocking(master, False)          # pełny bufor = wiadomość pominięta, jak w firmware
    port = os.ttyname(slave)
    st = Stanowisko(now=time.monotonic(), noise_a=args.szum_a, seed=args.ziarno)
    events = parse_events(args.zdarzenia)
    print(f"Simulated bench on {port}", flush=True)
    print(f"Run:  python controller/sterownik.py --port {port}")
    print("Keys: w workshop on/off, a sensor A unplug/plug, l laptop silent on/off, q quit", flush=True)
    key_fd = sys.stdin.fileno() if sys.stdin.isatty() else None
    old = termios.tcgetattr(key_fd) if key_fd is not None else None
    if key_fd is not None:
        tty.setcbreak(key_fd)
    t_start, buf = time.monotonic(), b""
    try:
        while True:
            now = time.monotonic()
            while events and now - t_start >= events[0][0]:
                _, name = events.pop(0)
                print(f"[{now - t_start:6.1f} s] {name}: {st.event(name, now)}")
            fds = [master] + ([key_fd] if key_fd is not None else [])
            ready, _, _ = select.select(fds, [], [], 0.01)
            if master in ready:
                buf += os.read(master, 4096)
                *lines, buf = buf.split(b"\n")
                for ln in lines:
                    st.receive(ln.decode(errors="replace").strip(), time.monotonic())
            if key_fd is not None and key_fd in ready:
                ch = os.read(key_fd, 1).decode(errors="replace")
                name = {"w": "warsztat", "a": "czujnik_a", "l": "laptop"}.get(ch)
                if ch == "q":
                    break
                if name:
                    print(f"[{now - t_start:6.1f} s] {name}: {st.event(name, time.monotonic())}")
            for msg in st.tick(time.monotonic()):
                try:
                    os.write(master, (msg + "\n").encode())
                except BlockingIOError:
                    pass
    finally:
        if old is not None:
            termios.tcsetattr(key_fd, termios.TCSADRAIN, old)


def main() -> None:
    ap = argparse.ArgumentParser(description="Simulated GridLight Depot 12 V bench (pretends to be the ESP32).")
    ap.add_argument("--pty", action="store_true", help="serve the protocol on a pseudo-terminal (macOS, Linux)")
    ap.add_argument("--zdarzenia", help="scene events, seconds from start: '5:warsztat,15:czujnik_a,30:laptop'")
    ap.add_argument("--szum-a", type=float, default=0.0, help="sensor noise, standard deviation in A (default 0)")
    ap.add_argument("--ziarno", type=int, default=0, help="random seed for the noise")
    args = ap.parse_args()
    if not args.pty:
        ap.error("use --pty, or run the controller with: python controller/sterownik.py --sym")
    run_pty(args)


if __name__ == "__main__":
    main()
