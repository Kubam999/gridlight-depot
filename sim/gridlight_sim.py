from __future__ import annotations

import copy
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

PARAMS_PATH = Path(__file__).resolve().parent.parent / "data" / "params.json"

EPS = 1e-6
READY_TOL_KWH = 0.5

FIXED_SPLITS = ("s10", "s67", "zegar")
MODES = FIXED_SPLITS + ("ctl",)
UNCONTROLLED = "bez"

SEASONS = {
    "srednio": "zuzycie_kwh_km",
    "zima_typowa": "zuzycie_zima_typowe_kwh_km",
    "zima_mroz": "zuzycie_zima_kwh_km",
}

WEEK_VARIANTS = {
    "przerwa_codziennie": {"midday": True, "friday_midday": True},
    "bez_przerwy_w_piatek": {"midday": True, "friday_midday": False},
    "bez_przerwy": {"midday": False, "friday_midday": False},
}


def load_params(path: Path = PARAMS_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def scenarios(p: dict, group: str) -> dict:
    return {name: sc for name, sc in p[group].items() if not name.startswith("_")}


def with_changes(p: dict, changes: dict) -> dict:
    q = copy.deepcopy(p)
    for key, value in changes.items():
        *path, last = key.split(".")
        node = q
        for part in path:
            node = node[part]
        node[last] = value
    return q


def allocate(limit_kw: float, building_kw: float, needs: list[bool], max_out_kw: float,
             can_take_kw: list[float] | None = None) -> list[float]:
    takes = can_take_kw or [max_out_kw] * len(needs)
    caps = [min(max_out_kw, take) if need else 0.0 for need, take in zip(needs, takes)]
    power = [0.0] * len(needs)
    free = max(0.0, limit_kw - building_kw)
    waiting = [i for i, cap in enumerate(caps) if cap > 0]
    while waiting:
        share = free / len(waiting)
        capped = [i for i in waiting if caps[i] <= share]
        if not capped:
            for i in waiting:
                power[i] = share
            break
        for i in capped:
            power[i] = caps[i]
            free -= caps[i]
        waiting = [i for i in waiting if i not in capped]
    return power


def workshop_on(t_h: float, scenario: dict, p: dict) -> bool:
    if not scenario["warsztat"]:
        return False
    start = scenario.get("warsztat_od_h", 0)
    spans = scenario.get("warsztat_w_oknie_h", [[start, start + p["zajezdnia"]["skok_warsztatu_h"]]])
    return any(a <= t_h < b for a, b in spans)


def workshop_window_h(p: dict) -> list[list[float]]:
    z, w = p["zajezdnia"], p["tydzien"]
    start, length, night = w.get("warsztat_od_h"), z["skok_warsztatu_h"], z["okno_noc_h"]
    if start is None:
        return []
    stays = [(w["przyjazd_h"], night, 0.0), (w["przerwa_od_h"], z["okno_noc_i_poludnie_h"] - night, night)]
    spans = []
    for clock0, stay_h, t0 in stays:
        offset = (start - clock0) % 24
        for a in (offset - 24, offset):
            lo, hi = max(a, 0.0), min(a + length, stay_h)
            if hi > lo + EPS:
                spans.append([t0 + lo, t0 + hi])
    return spans


def window_time(clock_h: float, p: dict) -> float | None:
    w, night = p["tydzien"], p["zajezdnia"]["okno_noc_h"]
    since_arrival = (clock_h - w["przyjazd_h"]) % 24
    if since_arrival < night - EPS:
        return since_arrival
    if w["przerwa_od_h"] - EPS <= clock_h < w["przerwa_do_h"] - EPS:
        return night + clock_h - w["przerwa_od_h"]
    return None


def building_kw(t_h: float, scenario: dict, p: dict) -> float:
    z = p["zajezdnia"]
    spike = scenario.get("skok_warsztatu_kw", z["skok_warsztatu_kw"])
    return z["budynek_bazowy_kw"] + (spike if workshop_on(t_h, scenario, p) else 0.0)


def worst_building_kw(p: dict) -> float:
    z = p["zajezdnia"]
    return z["budynek_bazowy_kw"] + z["skok_warsztatu_kw"]


def profile_kw(t_h: float, p: dict) -> float | None:
    z, c = p["zajezdnia"], p["sterownik"]
    hist = c["historia_warsztatu_h"]
    if hist is None:
        return None
    busy = any(a <= t_h < b for a, b in hist)
    return z["budynek_bazowy_kw"] + (z["skok_warsztatu_kw"] if busy else 0.0)


def hourly_profile(p: dict) -> list[float] | None:
    if p["sterownik"]["historia_warsztatu_h"] is None:
        return None
    dt, base = p["stanowisko"]["krok_symulacji_h"], float(p["zajezdnia"]["budynek_bazowy_kw"])
    profile = []
    for hour in range(24):
        times = [window_time(hour + k * dt, p) for k in range(round(1 / dt))]
        profile.append(max(base if t is None else profile_kw(t, p) for t in times))
    return profile


def safe_building_kw(safe_mode: str, p: dict, t_h: float, since_failure_h: float,
                     last_measured_kw: float) -> float:
    c = p["sterownik"]
    worst = worst_building_kw(p)
    if safe_mode == "najgorszy":
        return worst
    if safe_mode == "ostatni_pomiar":
        if since_failure_h < c["podtrzymanie_pomiaru_h"]:
            return last_measured_kw + c["margines_bezpieczny_kw"]
        return worst
    if safe_mode == "profil":
        prof = profile_kw(t_h, p)
        return worst if prof is None else prof + c["margines_bezpieczny_kw"]
    raise ValueError(safe_mode)


def fixed_split_kw(mode: str, t_h: float, p: dict) -> float:
    z = p["zajezdnia"]
    if mode == "s10":
        split = z["staly_podzial_kw"]
    else:
        usual = profile_kw(t_h, p) if mode == "zegar" else None
        building = worst_building_kw(p) if usual is None else usual
        split = (z["limit_przylacza_kw"] - building) / z["autobusy"]
    return max(0.0, min(z["maks_na_wyjscie_kw"], split))


def current_a(kw: float, p: dict) -> float:
    return kw * 1000 / (math.sqrt(3) * p["zajezdnia"]["napiecie_v"])


def trip_kw(p: dict) -> float:
    z = p["zajezdnia"]
    amps = z["krotnosc_wylaczenia"] * z["zabezpieczenie_przedlicznikowe_a"]
    return math.sqrt(3) * z["napiecie_v"] * amps / 1000


def protection_values(p: dict) -> dict:
    z = p["zajezdnia"]
    return {
        "prad_przy_mocy_umownej_a": round(current_a(z["limit_przylacza_kw"], p), 1),
        "prog_wylaczenia_a": round(z["krotnosc_wylaczenia"] * z["zabezpieczenie_przedlicznikowe_a"], 2),
        "prog_wylaczenia_kw": round(trip_kw(p), 1),
        **uncontrolled_charger_limits(p),
    }


def uncontrolled_charger_limits(p: dict) -> dict:
    z = p["zajezdnia"]
    n = z["autobusy"]
    return {
        "ladowarka_bez_sterowania_maks_kw": round((trip_kw(p) - z["budynek_bazowy_kw"]) / n, 1),
        "ladowarka_bez_sterowania_z_warsztatem_maks_kw": round((trip_kw(p) - worst_building_kw(p)) / n, 1),
    }


@dataclass
class Result:
    peak_kw: float
    trip: bool
    ready: int
    short_kwh: float
    energy_kwh: list[float]
    przekroczenie_kwh: float
    przekroczenie_h: float
    dostarczono_proc: int


def simulate(mode: str, scenario: dict, p: dict, safe_mode: str | None = None,
             trace: list | None = None) -> Result:
    z, s, c = p["zajezdnia"], p["stanowisko"], p["sterownik"]
    dt = s["krok_symulacji_h"]
    lim, setpoint, trip_limit = z["limit_przylacza_kw"], c["nastawa_kw"], trip_kw(p)
    need, max_out, n_bus = z["potrzeba_kwh_na_autobus"], z["maks_na_wyjscie_kw"], z["autobusy"]
    safe_mode = safe_mode or c["tryb_bezpieczny"]
    last_measured = z["budynek_bazowy_kw"]

    energy = [0.0] * n_bus
    peak, trip = 0.0, False
    over_kwh, over_h = 0.0, 0.0
    steps = round(scenario["okno_h"] / dt)
    for k in range(steps):
        t = k * dt
        assumed, state = None, None
        building = building_kw(t, scenario, p)
        present = [True] * n_bus
        if scenario["pozny_powrot"] and t < z["pozny_powrot_h"]:
            present[-1] = False
        wants = [pr and e < need - EPS for pr, e in zip(present, energy)]
        room = [(need - e) / dt for e in energy]

        if mode == "ctl":
            failed_at = scenario.get("awaria_od_h", 0)
            if scenario["czujnik"] or t < failed_at - EPS:
                assumed, state = building, "normal"
                last_measured = building
            else:
                assumed, state = safe_building_kw(safe_mode, p, t, t - failed_at, last_measured), "safe"
            power = allocate(setpoint, assumed, wants, max_out, room)
        elif mode in FIXED_SPLITS:
            each = fixed_split_kw(mode, t, p)
            power = [each if w else 0.0 for w in wants]
        elif mode == UNCONTROLLED:
            power = [scenario.get("moc_ladowarki_kw", max_out) if w else 0.0 for w in wants]
        else:
            raise ValueError(mode)

        power = [min(pw, r) for pw, r in zip(power, room)]
        total = building + sum(power)
        peak = max(peak, total)
        over_now = total > lim + EPS
        tripped_now = total > trip_limit + EPS
        if trace is not None:
            trace.append({"t_h": t, "budynek_kw": building, "budynek_przyjety_kw": assumed, "stan": state,
                          "obecne": present, "moc_kw": power, "energia_kwh": list(energy),
                          "pobor_kw": total, "przekroczenie": over_now, "wylaczenie": tripped_now})
        if tripped_now:
            trip = True
            break
        if over_now:
            over_kwh += (total - lim) * dt
            over_h += dt
        energy = [e + pw * dt for e, pw in zip(energy, power)]

    ready = sum(e >= need - READY_TOL_KWH for e in energy)
    short = sum(max(0.0, need - e) for e in energy)
    delivered = round(100 * sum(energy) / (n_bus * need))
    return Result(round(float(peak), 2), trip, ready, round(short, 1), [round(e, 1) for e in energy],
                  round(over_kwh, 1), round(over_h, 2), delivered)


def all_scenarios(p: dict) -> dict:
    return {**scenarios(p, "scenariusze"), **scenarios(p, "scenariusze_awarii")}


def table(p: dict | None = None) -> dict:
    p = p or load_params()
    out = {}
    for name, sc in scenarios(p, "scenariusze").items():
        out[name] = {m: simulate(m, sc, p).__dict__ for m in MODES}
    return out


def threshold_table(p: dict | None = None) -> dict:
    p = p or load_params()
    out = {}
    for name, sc in scenarios(p, "scenariusze_progowe").items():
        modes = (UNCONTROLLED,) if sc.get("bez_sterowania") else MODES
        out[name] = {m: simulate(m, sc, p).__dict__ for m in modes}
    return out


def safe_table(p: dict | None = None) -> dict:
    p = p or load_params()
    out = {}
    for name, sc in all_scenarios(p).items():
        if sc["czujnik"]:
            continue
        row = {"s10": simulate("s10", sc, p).__dict__}
        for safe_mode in p["tryby_bezpieczne"]:
            row[safe_mode] = simulate("ctl", sc, p, safe_mode=safe_mode).__dict__
        out[name] = row
    return out


def vehicle_state(day: int, clock_h: float, p: dict, midday: bool = True, friday_midday: bool = True) -> str:
    w = p["tydzien"]
    if day >= w["dni_robocze"]:
        return "zajezdnia"
    if w["wyjazd_h"] <= clock_h < w["przerwa_od_h"] or w["przerwa_do_h"] <= clock_h < w["przyjazd_h"]:
        return "jazda"
    if w["przerwa_od_h"] <= clock_h < w["przerwa_do_h"]:
        last_workday = day == w["dni_robocze"] - 1
        return "zajezdnia" if midday and (friday_midday or not last_workday) else "poza"
    return "zajezdnia"


def week_building_kw(day: int, clock_h: float, p: dict) -> float:
    z, w = p["zajezdnia"], p["tydzien"]
    start = w.get("warsztat_od_h")
    if start is None:
        return z["budynek_bazowy_kw"]
    start_day = day if clock_h >= start else (day - 1) % 7
    on = ((clock_h - start) % 24 < z["skok_warsztatu_h"]
          and (start_day < w["dni_robocze"] or w.get("warsztat_w_weekend", False)))
    return z["budynek_bazowy_kw"] + (z["skok_warsztatu_kw"] if on else 0.0)


def consumption_kwh_km(p: dict, winter: bool | str = False) -> float:
    season = winter if isinstance(winter, str) else ("zima_mroz" if winter else "srednio")
    return p["zajezdnia"][SEASONS[season]]


def simulate_week(p: dict, battery_kwh: float | None = None, winter: bool | str = True, midday: bool = True,
                  friday_midday: bool = True, trace: list | None = None) -> dict:
    z, w, c = p["zajezdnia"], p["tydzien"], p["sterownik"]
    dt = p["stanowisko"]["krok_symulacji_h"]
    n, eff = z["autobusy"], z["sprawnosc_ladowania"]
    per_km = consumption_kwh_km(p, winter)
    drive_h = (w["przerwa_od_h"] - w["wyjazd_h"]) + (w["przyjazd_h"] - w["przerwa_do_h"])
    drive_kw = z["przebieg_km"] * per_km / drive_h
    steps_per_day = round(24 / dt)

    deficit = [0.0] * n
    unmet = 0.0
    worst_by_week = []
    for week in range(w["tygodnie_symulacji"]):
        worst = 0.0
        for day in range(7):
            for k in range(steps_per_day):
                clock = k * dt
                state = vehicle_state(day, clock, p, midday, friday_midday)
                power = [0.0] * n
                if state == "jazda":
                    deficit = [d + drive_kw * dt for d in deficit]
                    if battery_kwh is not None:
                        unmet += sum(max(0.0, d - battery_kwh) for d in deficit)
                        deficit = [min(d, battery_kwh) for d in deficit]
                elif state == "zajezdnia":
                    wants = [d > EPS for d in deficit]
                    power = allocate(c["nastawa_kw"], week_building_kw(day, clock, p), wants,
                                     z["maks_na_wyjscie_kw"], [d / (eff * dt) for d in deficit])
                    deficit = [max(0.0, d - pw * eff * dt) for d, pw in zip(deficit, power)]
                worst = max(worst, max(deficit))
                if trace is not None:
                    trace.append({"tydzien": week, "dzien": day, "godzina": clock, "stan": state,
                                  "moc_kw": power, "deficyt_kwh": list(deficit)})
        worst_by_week.append(worst)
    return {"najglebszy_deficyt_kwh": worst_by_week, "brak_na_kursy_kwh": unmet}


def required_battery_kwh(p: dict, winter: bool | str = True, midday: bool = True,
                         friday_midday: bool = True) -> float | None:
    d = simulate_week(p, None, winter, midday, friday_midday)["najglebszy_deficyt_kwh"]
    if len(d) > 1 and d[-1] > d[-2] + READY_TOL_KWH:
        return None
    return round(d[-1], 1)


def usable_battery_kwh(p: dict) -> list[float]:
    z = p["zajezdnia"]
    return [round(b * z["glebokosc_rozladowania"], 1) for b in z["bateria_nominalna_kwh"]]


def battery_verdict(required_kwh: float | None, usable: list[float]) -> str:
    if required_kwh is None or required_kwh > usable[-1] + EPS:
        return "zadna"
    return "kazda" if required_kwh <= usable[0] + EPS else "tylko_najwieksza"


def week_table(p: dict | None = None) -> dict:
    p = p or load_params()
    usable = usable_battery_kwh(p)
    need = {season: {name: required_battery_kwh(p, season, **flags) for name, flags in WEEK_VARIANTS.items()}
            for season in SEASONS}
    verdict = {season: {name: battery_verdict(kwh, usable) for name, kwh in row.items()}
               for season, row in need.items()}
    return {"uzyteczna_bateria_kwh": usable, **need, "wystarcza_bateria": verdict}


def need_kwh(p: dict, winter: bool | str = False) -> float:
    z = p["zajezdnia"]
    return z["przebieg_km"] * consumption_kwh_km(p, winter) / z["sprawnosc_ladowania"]


def workshop_h_per_day(p: dict) -> float:
    return sum(b - a for a, b in workshop_window_h(p))


def daily_energy_kwh(p: dict, n_bus: int, window_h: float) -> float:
    z, c = p["zajezdnia"], p["sterownik"]
    free = c["nastawa_kw"] - z["budynek_bazowy_kw"]
    wh = workshop_h_per_day(p)
    cap = n_bus * z["maks_na_wyjscie_kw"]
    return min(free, cap) * (window_h - wh) + max(0.0, min(free - z["skok_warsztatu_kw"], cap)) * wh


def three_paths(p: dict, winter: bool | str = False, n_bus: int | None = None) -> dict:
    z, c = p["zajezdnia"], p["sterownik"]
    n = n_bus or z["autobusy"]
    window = z["okno_noc_i_poludnie_h"]
    need = need_kwh(p, winter)
    fits = 0
    while need > 0 and daily_energy_kwh(p, fits + 1, window) >= (fits + 1) * need:
        fits += 1
    headroom = z["limit_przylacza_kw"] - c["nastawa_kw"]
    workshop_kwh = z["skok_warsztatu_kw"] * workshop_h_per_day(p)
    connection = math.ceil(z["budynek_bazowy_kw"] + (n * need + workshop_kwh) / window + headroom - EPS)
    available = daily_energy_kwh(p, n, window)
    charger_too_small = need / window > z["maks_na_wyjscie_kw"] + EPS
    return {
        "autobusy": n,
        "potrzeba_kwh_na_autobus": round(need, 1),
        "zapas_kwh_na_dobe": round(available - n * need, 1),
        "miesci_sie_autobusow": fits,
        "dostarczono_proc": round(100 * min(1.0, available / (n * need))),
        "potrzebne_przylacze_kw": None if charger_too_small else connection,
        "moc_na_autobus_kw": round(need / window, 1),
        "bufor_kwh_na_dobe": None if charger_too_small else round(max(0.0, n * need - available), 1),
        "powod": "charger power too low" if charger_too_small else None,
    }


def bench_values(p: dict) -> dict:
    z, c, s = p["zajezdnia"], p["sterownik"], p["stanowisko"]

    def amps(kw: float) -> float:
        return round(kw / s["skala_kw_na_amper"], 4)

    no_laptop_kw = (c["nastawa_kw"] - worst_building_kw(p)) / z["autobusy"]
    return {
        "nastawa_a": amps(c["nastawa_kw"]),
        "wyjscie_maks_a": amps(z["maks_na_wyjscie_kw"]),
        "biuro_a": amps(z["budynek_bazowy_kw"]),
        "warsztat_a": amps(z["skok_warsztatu_kw"]),
        "bez_laptopa_kw_na_wyjscie": round(no_laptop_kw, 2),
        "bez_laptopa_a_na_wyjscie": amps(no_laptop_kw),
    }


def to_json(data, level: int = 0) -> str:
    def has_dict(v) -> bool:
        return isinstance(v, dict) or (isinstance(v, list) and any(has_dict(x) for x in v))

    pad, end = " " * (level + 1), "\n" + " " * level
    if isinstance(data, dict) and (level == 0 or any(has_dict(v) for v in data.values())):
        rows = [f"{pad}{json.dumps(k, ensure_ascii=False)}: {to_json(v, level + 1)}" for k, v in data.items()]
        return "{\n" + ",\n".join(rows) + end + "}"
    if isinstance(data, list) and has_dict(data):
        return "[\n" + ",\n".join(pad + to_json(v, level + 1) for v in data) + end + "]"
    return json.dumps(data, ensure_ascii=False)


def expected_results(p: dict | None = None) -> dict:
    p = p or load_params()
    return {
        "_opis": ("PLIK GENEROWANY, nie edytuj ręcznie. Odtwórz: python sim/gridlight_sim.py --json > "
                  "data/expected_results.json (z katalogu repo). Wyniki wzorcowe symulacji: testy, planer i "
                  "sterownik muszą je odtwarzać. wyniki: scenariusze doby × tryby (s10, s67, zegar, ctl); progi: "
                  "małe przekroczenie mocy umownej i brak sterowania; zabezpieczenie: prądy i próg wyłączenia; "
                  "tryb_bezpieczny: warianty przy awarii czujnika; tydzien: potrzebna użyteczna bateria na "
                  "autobus w kWh i porównanie z bateriami prawdziwych autobusów; sciezki: trzy ścieżki; "
                  "stanowisko: liczby w amperach stanowiska 12 V; przypadki: wynik planera (sim/planer.py) "
                  "dla trzech przypadków z params.json. Pola wyniku doby: trip = zadziałało zabezpieczenie "
                  "przedlicznikowe; przekroczenie_kwh i przekroczenie_h = energia i czas ponad mocą umowną; "
                  "dostarczono_proc = procent potrzebnej energii, który dostały autobusy; stoi przy każdej "
                  "liczbie gotowych pojazdów (ready, gotowe, miesci_sie_autobusow)."),
        "wyniki": table(p),
        "progi": threshold_table(p),
        "zabezpieczenie": protection_values(p),
        "tryb_bezpieczny": safe_table(p),
        "tydzien": week_table(p),
        "sciezki": {season: three_paths(p, season) for season in SEASONS},
        "stanowisko": bench_values(p),
        "przypadki": _cases(p),
    }


def _cases(p: dict) -> dict:
    import planer
    return planer.cases(p)


HEAD = (f"{'scenariusz':32} {'tryb':15} {'szczyt kW':>9} {'szczyt A':>8} {'ponad h':>7} {'ponad kWh':>9} "
        f"{'wyłącza':>8} {'gotowe':>7} {'brak kWh':>9} {'dost. %':>7}")


def _row(name: str, mode: str, r: dict, p: dict) -> str:
    return (f"{name:32} {mode:15} {r['peak_kw']:9.1f} {current_a(r['peak_kw'], p):8.0f} "
            f"{r['przekroczenie_h']:7.2f} {r['przekroczenie_kwh']:9.1f} {str(r['trip']):>8} "
            f"{r['ready']:>5}/{p['zajezdnia']['autobusy']} {r['short_kwh']:9.1f} {r['dostarczono_proc']:7d}")


def _print_table(title: str, rows: dict, p: dict) -> None:
    print(f"\n{title}\n{HEAD}")
    for name, cols in rows.items():
        for m, r in cols.items():
            print(_row(name, m, r, p))


def main() -> None:
    p = load_params()
    if "--json" in sys.argv[1:]:
        print(to_json(expected_results(p)))
        return
    z, prot = p["zajezdnia"], protection_values(p)
    print(f"Nastawa {p['sterownik']['nastawa_kw']} kW, tryb bezpieczny: {p['sterownik']['tryb_bezpieczny']}")
    print(f"Moc umowna {z['limit_przylacza_kw']} kW ({prot['prad_przy_mocy_umownej_a']} A), zabezpieczenie "
          f"{z['zabezpieczenie_przedlicznikowe_a']} A, wyłączenie powyżej {prot['prog_wylaczenia_a']} A "
          f"({prot['prog_wylaczenia_kw']} kW)")
    _print_table("Scenariusze", table(p), p)
    _print_table("Progi: małe przekroczenie i brak sterowania", threshold_table(p), p)
    _print_table("Tryb bezpieczny (awaria czujnika przez całe okno)", safe_table(p), p)
    week = week_table(p)
    usable = week["uzyteczna_bateria_kwh"]
    print(f"\nPotrzebna użyteczna bateria na autobus, kWh (bilans tygodniowy); "
          f"prawdziwe autobusy: {usable[0]} do {usable[1]} kWh")
    for season in SEASONS:
        print(f"  {season:12} " + "  ".join(f"{k}: {v} ({week['wystarcza_bateria'][season][k]})"
                                           for k, v in week[season].items()))
    print("\nTrzy ścieżki (doba, okno noc + południe)")
    for season in SEASONS:
        print(f"  {season:12} {three_paths(p, season)}")
    print(f"\nStanowisko 12 V: {bench_values(p)}")


if __name__ == "__main__":
    main()
