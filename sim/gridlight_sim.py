"""Rdzeń GridLight Depot: podział mocy, symulacja okna ładowania, tryb bezpieczny,
bilans tygodniowy baterii i trzy ścieżki dla planera.

Jedna implementacja dla planera, sterownika i testów. Parametry w data/params.json.
Uruchom: python sim/gridlight_sim.py          (drukuje tabele)
         python sim/gridlight_sim.py --json   (wyniki wzorcowe w formacie data/expected_results.json)
"""
from __future__ import annotations

import copy
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

PARAMS_PATH = Path(__file__).resolve().parent.parent / "data" / "params.json"

# Tolerancje numeryczne (to nie są dane zajezdni)
EPS = 1e-6              # porównania mocy i energii
READY_TOL_KWH = 0.5     # autobus jest gotowy, gdy brakuje mu mniej niż tyle

MODES = ("s10", "s67", "ctl")

# Warianty tygodnia: czy autobusy wracają do zajezdni w przerwie w południe
WEEK_VARIANTS = {
    "przerwa_codziennie": {"midday": True, "friday_midday": True},
    "bez_przerwy_w_piatek": {"midday": True, "friday_midday": False},
    "bez_przerwy": {"midday": False, "friday_midday": False},
}


def load_params(path: Path = PARAMS_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def with_changes(p: dict, changes: dict) -> dict:
    """Kopia parametrów ze zmianami, np. {"sterownik.nastawa_kw": 40}. Do wariantów, planera i testów."""
    q = copy.deepcopy(p)
    for key, value in changes.items():
        *path, last = key.split(".")
        node = q
        for part in path:
            node = node[part]
        node[last] = value
    return q


# ---------------------------------------------------------------- podział mocy

def allocate(limit_kw: float, building_kw: float, needs: list[bool], max_out_kw: float) -> list[float]:
    """Sterownik: równy podział wolnej mocy między pojazdy, które jeszcze potrzebują energii.

    limit_kw     moc, której zajezdnia ma nie przekroczyć: nastawa sterownika (38 kW) albo limit przyłącza
    building_kw  pobór budynku (zmierzony albo przyjęty w trybie bezpiecznym)
    needs        True dla wyjścia z podłączonym, nienaładowanym pojazdem
    max_out_kw   maksymalna moc jednego wyjścia
    """
    n = sum(needs)
    if n == 0:
        return [0.0] * len(needs)
    free = max(0.0, limit_kw - building_kw)
    each = min(max_out_kw, free / n)
    return [each if need else 0.0 for need in needs]


# ---------------------------------------------------------------- budynek i tryb bezpieczny

def workshop_on(t_h: float, scenario: dict, p: dict) -> bool:
    """Czy warsztat pracuje w chwili t_h (godziny od początku okna)."""
    if not scenario["warsztat"]:
        return False
    start = scenario.get("warsztat_od_h", 0)
    return start <= t_h < start + p["zajezdnia"]["skok_warsztatu_h"]


def building_kw(t_h: float, scenario: dict, p: dict) -> float:
    """Rzeczywisty pobór budynku: biuro, a w godzinach warsztatu także warsztat."""
    z = p["zajezdnia"]
    return z["budynek_bazowy_kw"] + (z["skok_warsztatu_kw"] if workshop_on(t_h, scenario, p) else 0.0)


def worst_building_kw(p: dict) -> float:
    z = p["zajezdnia"]
    return z["budynek_bazowy_kw"] + z["skok_warsztatu_kw"]


def profile_kw(t_h: float, p: dict) -> float | None:
    """Profil godzinowy: najwyższy pobór budynku o tej porze w ostatnich historia_dni dniach.

    W symulacji historia to pobór bazowy plus warsztat w godzinach historia_warsztatu_h.
    None, gdy historii nie ma (np. pierwszy tydzień pracy sterownika)."""
    z, c = p["zajezdnia"], p["sterownik"]
    hist = c["historia_warsztatu_h"]
    if hist is None:
        return None
    busy = any(a <= t_h < b for a, b in hist)
    return z["budynek_bazowy_kw"] + (z["skok_warsztatu_kw"] if busy else 0.0)


def safe_building_kw(safe_mode: str, p: dict, t_h: float, since_failure_h: float,
                     last_measured_kw: float) -> float:
    """Pobór budynku, który sterownik przyjmuje, gdy czujnik nie działa.

    safe_mode         'najgorszy', 'ostatni_pomiar' albo 'profil' (klucze params["tryby_bezpieczne"])
    t_h               pora w oknie ładowania (h od początku okna), potrzebna profilowi
    since_failure_h   czas od awarii czujnika (h), potrzebny wariantowi 'ostatni_pomiar'
    last_measured_kw  ostatni poprawny pomiar budynku
    """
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


# ---------------------------------------------------------------- doba: okno ładowania

@dataclass
class Result:
    peak_kw: float
    trip: bool
    ready: int
    short_kwh: float
    energy_kwh: list[float]


def simulate(mode: str, scenario: dict, p: dict, safe_mode: str | None = None,
             trace: list | None = None) -> Result:
    """Symulacja okna ładowania co krok_symulacji_h.

    mode       's10' stały 3x10 kW, 's67' stały na najgorszy pobór budynku, 'ctl' sterownik z nastawą
    scenario   słownik z params.json: okno_h, warsztat, warsztat_od_h (domyślnie 0), pozny_powrot, czujnik
    safe_mode  wariant trybu bezpiecznego przy awarii czujnika; domyślnie sterownik.tryb_bezpieczny
    trace      lista; jeśli podana, dopisujemy do niej stan każdego kroku (wykresy, panel, testy)

    Czujnik psuje się na początku okna, więc ostatni poprawny pomiar to pobór bazowy budynku.
    Wyłączenie przyłącza (pobór powyżej limitu) kończy ładowanie do końca okna, jak w arkuszu.
    """
    z, s, c = p["zajezdnia"], p["stanowisko"], p["sterownik"]
    dt = s["krok_symulacji_h"]
    lim, setpoint = z["limit_przylacza_kw"], c["nastawa_kw"]
    need, max_out, n_bus = z["potrzeba_kwh_na_autobus"], z["maks_na_wyjscie_kw"], z["autobusy"]
    safe_mode = safe_mode or c["tryb_bezpieczny"]
    last_measured = z["budynek_bazowy_kw"]

    energy = [0.0] * n_bus
    peak, trip = 0.0, False
    steps = round(scenario["okno_h"] / dt)
    for k in range(steps):
        t = k * dt
        building = building_kw(t, scenario, p)
        present = [True] * n_bus
        if scenario["pozny_powrot"] and t < z["pozny_powrot_h"]:
            present[-1] = False
        wants = [pr and e < need - EPS for pr, e in zip(present, energy)]

        if mode == "ctl":
            if scenario["czujnik"]:
                assumed = building
            else:
                assumed = safe_building_kw(safe_mode, p, t, t, last_measured)
            power = allocate(setpoint, assumed, wants, max_out)
        elif mode == "s10":
            power = [z["staly_podzial_kw"] if w else 0.0 for w in wants]
        elif mode == "s67":
            power = [(lim - worst_building_kw(p)) / n_bus if w else 0.0 for w in wants]
        else:
            raise ValueError(mode)

        power = [min(pw, (need - e) / dt) for pw, e in zip(power, energy)]
        total = building + sum(power)
        peak = max(peak, total)
        tripped_now = total > lim + EPS
        if trace is not None:
            trace.append({"t_h": t, "budynek_kw": building, "obecne": present, "moc_kw": power,
                          "pobor_kw": total, "wylaczenie": tripped_now})
        if tripped_now:
            trip = True
            break
        energy = [e + pw * dt for e, pw in zip(energy, power)]

    ready = sum(e >= need - READY_TOL_KWH for e in energy)
    short = sum(max(0.0, need - e) for e in energy)
    return Result(round(peak, 2), trip, ready, round(short, 1), [round(e, 1) for e in energy])


def all_scenarios(p: dict) -> dict:
    return {**p["scenariusze"], **p["scenariusze_awarii"]}


def table(p: dict | None = None) -> dict:
    """Tabela scenariuszy: każdy scenariusz × tryby s10, s67, ctl."""
    p = p or load_params()
    out = {}
    for name, sc in p["scenariusze"].items():
        out[name] = {m: simulate(m, sc, p).__dict__ for m in MODES}
    return out


def safe_table(p: dict | None = None) -> dict:
    """Tabela trybu bezpiecznego: scenariusze z awarią czujnika × stały podział i warianty trybu bezpiecznego."""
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


# ---------------------------------------------------------------- tydzień: bilans baterii

def vehicle_state(day: int, clock_h: float, p: dict, midday: bool = True, friday_midday: bool = True) -> str:
    """Gdzie są autobusy: 'jazda', 'zajezdnia' albo 'poza' (przerwa w południe poza zajezdnią).

    day: 0 = poniedziałek; dni od dni_robocze w górę to weekend w zajezdni.
    midday=False: przerwa w południe zawsze poza zajezdnią.
    friday_midday=False: w ostatni dzień roboczy przerwa w południe poza zajezdnią."""
    w = p["tydzien"]
    if day >= w["dni_robocze"]:
        return "zajezdnia"
    if w["wyjazd_h"] <= clock_h < w["przerwa_od_h"] or w["przerwa_do_h"] <= clock_h < w["przyjazd_h"]:
        return "jazda"
    if w["przerwa_od_h"] <= clock_h < w["przerwa_do_h"]:
        last_workday = day == w["dni_robocze"] - 1
        return "zajezdnia" if midday and (friday_midday or not last_workday) else "poza"
    return "zajezdnia"


def simulate_week(p: dict, battery_kwh: float | None = None, winter: bool = True, midday: bool = True,
                  friday_midday: bool = True, trace: list | None = None) -> dict:
    """Bilans baterii autobusów w kolejnych tygodniach, krok krok_symulacji_h.

    Liczymy deficyt każdego autobusu, czyli ile energii brakuje mu do pełnej baterii.
    Start: baterie pełne w poniedziałek o 0:00. Budynek: pobór bazowy, czujnik działa.
    battery_kwh: użyteczna pojemność baterii; None = bez limitu (do liczenia potrzebnej pojemności).
    Zwraca najgłębszy deficyt w każdym tygodniu i energię, której zabrakło na kursy.
    """
    z, w, c = p["zajezdnia"], p["tydzien"], p["sterownik"]
    dt = p["stanowisko"]["krok_symulacji_h"]
    n, eff = z["autobusy"], z["sprawnosc_ladowania"]
    per_km = z["zuzycie_zima_kwh_km"] if winter else z["zuzycie_kwh_km"]
    drive_h = (w["przerwa_od_h"] - w["wyjazd_h"]) + (w["przyjazd_h"] - w["przerwa_do_h"])
    drive_kw = z["przebieg_km"] * per_km / drive_h          # pobór z baterii w czasie kursu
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
                    power = allocate(c["nastawa_kw"], z["budynek_bazowy_kw"], wants, z["maks_na_wyjscie_kw"])
                    power = [min(pw, d / (eff * dt)) for pw, d in zip(power, deficit)]
                    deficit = [max(0.0, d - pw * eff * dt) for d, pw in zip(deficit, power)]
                worst = max(worst, max(deficit))
                if trace is not None:
                    trace.append({"tydzien": week, "dzien": day, "godzina": clock, "stan": state,
                                  "moc_kw": power, "deficyt_kwh": list(deficit)})
        worst_by_week.append(worst)
    return {"najglebszy_deficyt_kwh": worst_by_week, "brak_na_kursy_kwh": unmet}


def required_battery_kwh(p: dict, winter: bool = True, midday: bool = True,
                         friday_midday: bool = True) -> float | None:
    """Najmniejsza użyteczna pojemność baterii na autobus (kWh), przy której tydzień się domyka.

    None, gdy deficyt rośnie z tygodnia na tydzień, czyli weekend nie odrabia strat."""
    d = simulate_week(p, None, winter, midday, friday_midday)["najglebszy_deficyt_kwh"]
    if len(d) > 1 and d[-1] > d[-2] + READY_TOL_KWH:
        return None
    return round(d[-1], 1)


def week_table(p: dict | None = None) -> dict:
    """Potrzebna użyteczna bateria na autobus (kWh): średnio i zimą, w trzech wariantach przerwy w południe.
    Bez wyboru wariantu bazowego: to zależy od rozkładu przewoźnika."""
    p = p or load_params()
    return {season: {name: required_battery_kwh(p, season == "zima", **flags)
                     for name, flags in WEEK_VARIANTS.items()}
            for season in ("srednio", "zima")}


# ---------------------------------------------------------------- trzy ścieżki dla planera

def need_kwh(p: dict, winter: bool = False) -> float:
    """Energia z sieci na autobus na dobę: przebieg × zużycie / sprawność ładowania."""
    z = p["zajezdnia"]
    per_km = z["zuzycie_zima_kwh_km"] if winter else z["zuzycie_kwh_km"]
    return z["przebieg_km"] * per_km / z["sprawnosc_ladowania"]


def daily_energy_kwh(p: dict, n_bus: int, window_h: float) -> float:
    """Energia, którą sterownik może oddać autobusom w oknie postoju (nastawa − budynek, limit wyjść)."""
    z, c = p["zajezdnia"], p["sterownik"]
    return min(c["nastawa_kw"] - z["budynek_bazowy_kw"], n_bus * z["maks_na_wyjscie_kw"]) * window_h


def three_paths(p: dict, winter: bool = False, n_bus: int | None = None) -> dict:
    """Trzy ścieżki dla planera, bilans doby w oknie noc + południe:

    1. sterowanie na obecnym przyłączu: ile autobusów domyka dobę i jaki zostaje zapas,
    2. rozbudowa przyłącza: moc przyłącza, przy której doba się domyka (ten sam zapas do limitu),
    3. bufor bateryjny: ile energii na dobę musi dołożyć bufor przy obecnym przyłączu.
    Bilans tygodniowy (bateria autobusu zamiast bufora) jest w week_table.
    """
    z, c = p["zajezdnia"], p["sterownik"]
    n = n_bus or z["autobusy"]
    window = z["okno_noc_i_poludnie_h"]
    need = need_kwh(p, winter)
    fits = 0
    while need > 0 and daily_energy_kwh(p, fits + 1, window) >= (fits + 1) * need:
        fits += 1
    headroom = z["limit_przylacza_kw"] - c["nastawa_kw"]
    connection = math.ceil(z["budynek_bazowy_kw"] + n * need / window + headroom - EPS)
    available = daily_energy_kwh(p, n, window)
    return {
        "autobusy": n,
        "potrzeba_kwh_na_autobus": round(need, 1),
        "zapas_kwh_na_dobe": round(available - n * need, 1),
        "miesci_sie_autobusow": fits,
        "potrzebne_przylacze_kw": connection,
        "moc_na_autobus_kw": round(need / window, 1),
        "bufor_kwh_na_dobe": round(max(0.0, n * need - available), 1),
    }


# ---------------------------------------------------------------- stanowisko 12 V

def bench_values(p: dict) -> dict:
    """Liczby dla sterownika i firmware w amperach stanowiska (skala z params.json).

    bez_laptopa_*: stały podział, który firmware ustawia, gdy laptop milczy (SAFE_DUTY). Firmware
    nie zna profilu budynku, więc liczy z najgorszego przypadku: (nastawa − biuro − warsztat) / autobusy."""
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


# ---------------------------------------------------------------- wyniki wzorcowe i wydruk

def sheet_params(p: dict) -> dict:
    """Parametry jak w arkuszu „Model energetyczny”: nastawa równa limitowi, tryb bezpieczny = najgorszy przypadek."""
    return with_changes(p, {"sterownik.nastawa_kw": p["zajezdnia"]["limit_przylacza_kw"],
                            "sterownik.tryb_bezpieczny": "najgorszy"})


def expected_results(p: dict | None = None) -> dict:
    p = p or load_params()
    return {
        "_opis": ("Wyniki wzorcowe symulacji (python sim/gridlight_sim.py --json). Testy, planer i sterownik "
                  "muszą je odtwarzać. wyniki: nastawa i tryb bezpieczny z params.json; arkusz_40kw: nastawa "
                  "równa limitowi i tryb najgorszy, jak w arkuszu Model energetyczny; tydzien: potrzebna "
                  "użyteczna bateria na autobus w kWh."),
        "wyniki": table(p),
        "tryb_bezpieczny": safe_table(p),
        "tydzien": week_table(p),
        "sciezki": {"srednio": three_paths(p, False), "zima": three_paths(p, True)},
        "stanowisko": bench_values(p),
        "arkusz_40kw": table(sheet_params(p)),
    }


def _row(name: str, mode: str, r: dict, n_bus: int) -> str:
    return (f"{name:32} {mode:15} {r['peak_kw']:9.1f} {str(r['trip']):>8} "
            f"{r['ready']:>5}/{n_bus} {r['short_kwh']:9.1f}")


def main() -> None:
    p = load_params()
    if "--json" in sys.argv[1:]:
        print(json.dumps(expected_results(p), ensure_ascii=False, indent=2))
        return
    n = p["zajezdnia"]["autobusy"]
    head = f"{'scenariusz':32} {'tryb':15} {'szczyt kW':>9} {'wyłącza':>8} {'gotowe':>7} {'brak kWh':>9}"
    print(f"Nastawa {p['sterownik']['nastawa_kw']} kW, tryb bezpieczny: {p['sterownik']['tryb_bezpieczny']}\n")
    print(head)
    for name, modes in table(p).items():
        for m, r in modes.items():
            print(_row(name, m, r, n))
    print("\nTryb bezpieczny (awaria czujnika przez całe okno)\n" + head)
    for name, cols in safe_table(p).items():
        for m, r in cols.items():
            print(_row(name, m, r, n))
    print("\nPotrzebna użyteczna bateria na autobus, kWh (bilans tygodniowy)")
    for season, row in week_table(p).items():
        print(f"  {season:8} " + "  ".join(f"{k}: {v}" for k, v in row.items()))
    print("\nTrzy ścieżki (doba, okno noc + południe)")
    for season, winter in (("srednio", False), ("zima", True)):
        print(f"  {season:8} {three_paths(p, winter)}")
    print(f"\nStanowisko 12 V: {bench_values(p)}")


if __name__ == "__main__":
    main()
