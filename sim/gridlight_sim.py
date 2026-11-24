"""Rdzeń GridLight Depot: podział mocy i symulacja okna ładowania.

Jedna implementacja dla planera, sterownika i testów. Parametry w data/params.json.
Uruchom: python sim/gridlight_sim.py  (drukuje tabelę scenariuszy)
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

PARAMS_PATH = Path(__file__).resolve().parent.parent / "data" / "params.json"


def load_params(path: Path = PARAMS_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def allocate(limit_kw: float, building_kw: float, needs: list[bool], max_out_kw: float) -> list[float]:
    """Sterownik: równy podział wolnej mocy między pojazdy, które jeszcze potrzebują energii.

    limit_kw     limit przyłącza
    building_kw  pobór budynku (zmierzony albo założony najgorszy przypadek)
    needs        True dla wyjścia z podłączonym, nienaładowanym pojazdem
    max_out_kw   maksymalna moc jednego wyjścia
    """
    n = sum(needs)
    if n == 0:
        return [0.0] * len(needs)
    free = max(0.0, limit_kw - building_kw)
    each = min(max_out_kw, free / n)
    return [each if need else 0.0 for need in needs]


@dataclass
class Result:
    peak_kw: float
    trip: bool
    ready: int
    short_kwh: float
    energy_kwh: list[float]


def simulate(mode: str, scenario: dict, p: dict) -> Result:
    """Symulacja okna ładowania co krok_symulacji_h.

    mode: 's10' stały 3x10 kW, 's67' stały na najgorszy pobór budynku, 'ctl' sterownik.
    """
    z, s = p["zajezdnia"], p["stanowisko"]
    dt = s["krok_symulacji_h"]
    lim, base, spike = z["limit_przylacza_kw"], z["budynek_bazowy_kw"], z["skok_warsztatu_kw"]
    need, max_out, n_bus = z["potrzeba_kwh_na_autobus"], z["maks_na_wyjscie_kw"], z["autobusy"]
    worst_building = base + spike

    energy = [0.0] * n_bus
    peak, trip = 0.0, False
    steps = round(scenario["okno_h"] / dt)
    for k in range(steps):
        t = k * dt
        building = base + (spike if scenario["warsztat"] and t < z["skok_warsztatu_h"] else 0.0)
        present = [True] * n_bus
        if scenario["pozny_powrot"] and t < z["pozny_powrot_h"]:
            present[-1] = False
        wants = [pr and e < need - 1e-6 for pr, e in zip(present, energy)]

        if mode == "ctl":
            assumed = building if scenario["czujnik"] else worst_building
            power = allocate(lim, assumed, wants, max_out)
        elif mode == "s10":
            power = [z["staly_podzial_kw"] if w else 0.0 for w in wants]
        elif mode == "s67":
            power = [(lim - worst_building) / n_bus if w else 0.0 for w in wants]
        else:
            raise ValueError(mode)

        power = [min(pw, (need - e) / dt) for pw, e in zip(power, energy)]
        total = building + sum(power)
        peak = max(peak, total)
        if total > lim + 1e-6:
            trip = True
            break
        energy = [e + pw * dt for e, pw in zip(energy, power)]

    ready = sum(e >= need - 0.5 for e in energy)
    short = sum(max(0.0, need - e) for e in energy)
    return Result(round(peak, 2), trip, ready, round(short, 1), [round(e, 1) for e in energy])


def table(p: dict | None = None) -> dict:
    p = p or load_params()
    out = {}
    for name, sc in p["scenariusze"].items():
        out[name] = {m: simulate(m, sc, p).__dict__ for m in ("s10", "s67", "ctl")}
    return out


if __name__ == "__main__":
    res = table()
    print(f"{'scenariusz':22} {'tryb':5} {'szczyt kW':>9} {'wyłącza':>8} {'gotowe':>7} {'brak kWh':>9}")
    for name, modes in res.items():
        for m, r in modes.items():
            print(f"{name:22} {m:5} {r['peak_kw']:9.1f} {str(r['trip']):>8} {r['ready']:>5}/3 {r['short_kwh']:9.1f}")
