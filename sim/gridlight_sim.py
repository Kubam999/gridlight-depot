"""Rdzeń GridLight Depot: podział mocy, symulacja okna ładowania, tryb bezpieczny,
bilans tygodniowy baterii i trzy ścieżki dla planera.

Jedna implementacja dla planera, sterownika i testów. Parametry w data/params.json.
Uruchom: python sim/gridlight_sim.py          (drukuje tabele)
         python sim/gridlight_sim.py --json > data/expected_results.json   (odtwarza wyniki wzorcowe)

Dwie osie czasu:
- czas okna ładowania t_h: godziny postoju liczone od przyjazdu, najpierw noc, zaraz po niej przerwa
  w południe (simulate, workshop_on, profile_kw, historia_warsztatu_h);
- godzina zegara 0–24 (sekcja tydzien w params.json, simulate_week, hourly_profile).
workshop_window_h i window_time przeliczają jedną na drugą.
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

FIXED_SPLITS = ("s10", "s67", "zegar")     # stałe podziały bez pomiaru: punkty odniesienia (fixed_split_kw)
MODES = FIXED_SPLITS + ("ctl",)            # kolumny głównej tabeli scenariuszy
UNCONTROLLED = "bez"    # bez sterowania: tylko scenariusze z polem bez_sterowania

# Zużycie energii na kilometr w bilansie tygodniowym i trzech ścieżkach (klucze params["zajezdnia"])
SEASONS = {
    "srednio": "zuzycie_kwh_km",
    "zima_typowa": "zuzycie_zima_typowe_kwh_km",
    "zima_mroz": "zuzycie_zima_kwh_km",
}

# Warianty tygodnia: czy autobusy wracają do zajezdni w przerwie w południe
WEEK_VARIANTS = {
    "przerwa_codziennie": {"midday": True, "friday_midday": True},
    "bez_przerwy_w_piatek": {"midday": True, "friday_midday": False},
    "bez_przerwy": {"midday": False, "friday_midday": False},
}


def load_params(path: Path = PARAMS_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def scenarios(p: dict, group: str) -> dict:
    """Scenariusze z grupy params[group], bez pól opisowych (klucze od „_”)."""
    return {name: sc for name, sc in p[group].items() if not name.startswith("_")}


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

def allocate(limit_kw: float, building_kw: float, needs: list[bool], max_out_kw: float,
             can_take_kw: list[float] | None = None) -> list[float]:
    """Sterownik: równy podział wolnej mocy między pojazdy, które jeszcze potrzebują energii.

    limit_kw     moc, której zajezdnia ma nie przekroczyć: nastawa sterownika (38 kW) albo limit przyłącza
    building_kw  pobór budynku (zmierzony albo przyjęty w trybie bezpiecznym)
    needs        True dla wyjścia z podłączonym, nienaładowanym pojazdem
    max_out_kw   maksymalna moc jednego wyjścia
    can_take_kw  ile najwyżej każdy pojazd może teraz przyjąć (tyle, ile brakuje mu do pełna, albo moc,
                 którą ładowarka zgłasza w MeterValues); None = każdy przyjmie pełną moc wyjścia

    Moc, której pojazd nie może przyjąć, wraca do pozostałych, więc nic nie zostaje przydzielone na darmo.
    """
    takes = can_take_kw or [max_out_kw] * len(needs)
    caps = [min(max_out_kw, take) if need else 0.0 for need, take in zip(needs, takes)]
    power = [0.0] * len(needs)
    free = max(0.0, limit_kw - building_kw)
    waiting = [i for i, cap in enumerate(caps) if cap > 0]
    while waiting:
        share = free / len(waiting)
        capped = [i for i in waiting if caps[i] <= share]
        if not capped:                      # nikogo nie ogranicza własny limit: równy podział reszty
            for i in waiting:
                power[i] = share
            break
        for i in capped:                    # ograniczeni biorą swoje maksimum, resztę dzielimy dalej
            power[i] = caps[i]
            free -= caps[i]
        waiting = [i for i in waiting if i not in capped]
    return power


# ---------------------------------------------------------------- budynek i tryb bezpieczny

def workshop_on(t_h: float, scenario: dict, p: dict) -> bool:
    """Czy warsztat pracuje w chwili t_h (czas okna ładowania).

    Scenariusz podaje początek (warsztat_od_h, domyślnie 0, przez skok_warsztatu_h) albo gotowe przedziały
    czasu okna (warsztat_w_oknie_h); tak robi planer, który liczy je z godzin zegara (workshop_window_h)."""
    if not scenario["warsztat"]:
        return False
    start = scenario.get("warsztat_od_h", 0)
    spans = scenario.get("warsztat_w_oknie_h", [[start, start + p["zajezdnia"]["skok_warsztatu_h"]]])
    return any(a <= t_h < b for a, b in spans)


def workshop_window_h(p: dict) -> list[list[float]]:
    """Przedziały czasu okna ładowania, w których pracuje warsztat w roboczą dobę: część wspólna godzin
    warsztatu (tydzien.warsztat_od_h przez zajezdnia.skok_warsztatu_h, na zegarze) z postojem pojazdów.

    Zajezdnia referencyjna: warsztat 19:00–21:00, przyjazd 19:00 → [[0, 2]]. Warsztat w godzinach kursów
    nie zabiera ładowaniu nic → []. Bez warsztatu (warsztat_od_h = null) → []."""
    z, w = p["zajezdnia"], p["tydzien"]
    start, length, night = w.get("warsztat_od_h"), z["skok_warsztatu_h"], z["okno_noc_h"]
    if start is None:
        return []
    # odcinki postoju: (godzina zegara na początku, długość, początek w czasie okna)
    stays = [(w["przyjazd_h"], night, 0.0), (w["przerwa_od_h"], z["okno_noc_i_poludnie_h"] - night, night)]
    spans = []
    for clock0, stay_h, t0 in stays:
        offset = (start - clock0) % 24              # tyle godzin po początku postoju zaczyna się warsztat
        for a in (offset - 24, offset):             # także warsztat, który zaczął się przed postojem
            lo, hi = max(a, 0.0), min(a + length, stay_h)
            if hi > lo + EPS:
                spans.append([t0 + lo, t0 + hi])
    return spans


def window_time(clock_h: float, p: dict) -> float | None:
    """Czas okna ładowania dla godziny zegara w roboczą dobę; None, gdy pojazdy są na kursie."""
    w, night = p["tydzien"], p["zajezdnia"]["okno_noc_h"]
    since_arrival = (clock_h - w["przyjazd_h"]) % 24
    if since_arrival < night - EPS:
        return since_arrival
    if w["przerwa_od_h"] - EPS <= clock_h < w["przerwa_do_h"] - EPS:
        return night + clock_h - w["przerwa_od_h"]
    return None


def building_kw(t_h: float, scenario: dict, p: dict) -> float:
    """Rzeczywisty pobór budynku: biuro, a w godzinach warsztatu także warsztat.

    Scenariusz może podać własny skok_warsztatu_kw (np. małe przekroczenie)."""
    z = p["zajezdnia"]
    spike = scenario.get("skok_warsztatu_kw", z["skok_warsztatu_kw"])
    return z["budynek_bazowy_kw"] + (spike if workshop_on(t_h, scenario, p) else 0.0)


def worst_building_kw(p: dict) -> float:
    """Najgorszy pobór budynku: biuro i warsztat naraz."""
    z = p["zajezdnia"]
    return z["budynek_bazowy_kw"] + z["skok_warsztatu_kw"]


def profile_kw(t_h: float, p: dict) -> float | None:
    """Profil godzinowy: najwyższy pobór budynku o tej porze w ostatnich historia_dni dniach.

    t_h: czas okna ładowania. W symulacji historia to pobór bazowy plus warsztat w godzinach
    historia_warsztatu_h. None, gdy historii nie ma (np. pierwszy tydzień pracy sterownika)."""
    z, c = p["zajezdnia"], p["sterownik"]
    hist = c["historia_warsztatu_h"]
    if hist is None:
        return None
    busy = any(a <= t_h < b for a, b in hist)
    return z["budynek_bazowy_kw"] + (z["skok_warsztatu_kw"] if busy else 0.0)


def hourly_profile(p: dict) -> list[float] | None:
    """Profil budynku na każdą godzinę zegara (0–23), bez marginesu: to, co sterownik zebrałby z historia_dni
    dni. Na stanowisku laptop wczytuje go z pliku data/profil_budynku.json (sim/demo.py) i dodaje
    margines_bezpieczny_kw. None, gdy historii nie ma."""
    if p["sterownik"]["historia_warsztatu_h"] is None:
        return None
    dt, base = p["stanowisko"]["krok_symulacji_h"], float(p["zajezdnia"]["budynek_bazowy_kw"])
    profile = []
    for hour in range(24):                          # najwyższy pobór w tej godzinie; w czasie kursów bazowy
        times = [window_time(hour + k * dt, p) for k in range(round(1 / dt))]
        profile.append(max(base if t is None else profile_kw(t, p) for t in times))
    return profile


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


def fixed_split_kw(mode: str, t_h: float, p: dict) -> float:
    """Moc na pojazd w stałych podziałach bez pomiaru, czyli w punktach odniesienia dla sterownika.

    s10    stałe 10 kW (staly_podzial_kw), bez względu na budynek
    s67    bezpieczny stały podział: (moc umowna − biuro − warsztat) / pojazdy przez całą dobę
    zegar  harmonogram na zegarze: w zwykłych godzinach warsztatu (historia_warsztatu_h) jak s67,
           poza nimi (moc umowna − biuro) / pojazdy; bez historii jak s67. Nie mierzy, więc nie widzi
           warsztatu o innej porze
    Ładowarka nie da więcej niż maks_na_wyjscie_kw, a podział nie schodzi poniżej zera."""
    z = p["zajezdnia"]
    if mode == "s10":
        split = z["staly_podzial_kw"]
    else:
        usual = profile_kw(t_h, p) if mode == "zegar" else None
        building = worst_building_kw(p) if usual is None else usual
        split = (z["limit_przylacza_kw"] - building) / z["autobusy"]
    return max(0.0, min(z["maks_na_wyjscie_kw"], split))


# ---------------------------------------------------------------- moc umowna i zabezpieczenie

def current_a(kw: float, p: dict) -> float:
    """Prąd fazowy przyłącza przy mocy kw: P = √3 × U × I, cos φ = 1."""
    return kw * 1000 / (math.sqrt(3) * p["zajezdnia"]["napiecie_v"])


def trip_kw(p: dict) -> float:
    """Moc, powyżej której zabezpieczenie przedlicznikowe wyłącza przyłącze (krotnosc_wylaczenia × In).

    Poniżej tego progu pobór ponad limit to przekroczenie mocy umownej, a nie wyłączenie."""
    z = p["zajezdnia"]
    amps = z["krotnosc_wylaczenia"] * z["zabezpieczenie_przedlicznikowe_a"]
    return math.sqrt(3) * z["napiecie_v"] * amps / 1000


def protection_values(p: dict) -> dict:
    """Prądy i próg wyłączenia do tabel i README."""
    z = p["zajezdnia"]
    return {
        "prad_przy_mocy_umownej_a": round(current_a(z["limit_przylacza_kw"], p), 1),
        "prog_wylaczenia_a": round(z["krotnosc_wylaczenia"] * z["zabezpieczenie_przedlicznikowe_a"], 2),
        "prog_wylaczenia_kw": round(trip_kw(p), 1),
        **uncontrolled_charger_limits(p),
    }


def uncontrolled_charger_limits(p: dict) -> dict:
    """Największa moc ładowarki, przy której zajezdnia bez sterownika jeszcze nie wyłącza przyłącza
    (wszystkie ładowarki pełną mocą): przy samym biurze i w godzinach warsztatu."""
    z = p["zajezdnia"]
    n = z["autobusy"]
    return {
        "ladowarka_bez_sterowania_maks_kw": round((trip_kw(p) - z["budynek_bazowy_kw"]) / n, 1),
        "ladowarka_bez_sterowania_z_warsztatem_maks_kw": round((trip_kw(p) - worst_building_kw(p)) / n, 1),
    }


# ---------------------------------------------------------------- doba: okno ładowania

@dataclass
class Result:
    peak_kw: float
    trip: bool                  # zadziałało zabezpieczenie przedlicznikowe
    ready: int
    short_kwh: float
    energy_kwh: list[float]
    przekroczenie_kwh: float    # energia pobrana ponad moc umowną
    przekroczenie_h: float      # czas z poborem ponad moc umowną
    dostarczono_proc: int       # ile procent potrzebnej energii dostały autobusy


def simulate(mode: str, scenario: dict, p: dict, safe_mode: str | None = None,
             trace: list | None = None) -> Result:
    """Symulacja okna ładowania co krok_symulacji_h.

    mode       's10' stały 3x10 kW, 's67' stały na najgorszy pobór budynku, 'zegar' harmonogram na zegarze
               (trzy stałe podziały bez pomiaru, fixed_split_kw), 'ctl' sterownik z nastawą,
               'bez' każda ładowarka pełną mocą (bez sterowania): maks_na_wyjscie_kw albo moc_ladowarki_kw ze scenariusza
    scenario   słownik z params.json: okno_h, warsztat, warsztat_od_h (domyślnie 0) albo warsztat_w_oknie_h,
               pozny_powrot, czujnik, awaria_od_h (gdy czujnik = false: od kiedy czujnik nie działa,
               domyślnie 0, czyli od początku okna)
    safe_mode  wariant trybu bezpiecznego przy awarii czujnika; domyślnie sterownik.tryb_bezpieczny
    trace      lista; jeśli podana, dopisujemy do niej stan każdego kroku (wykresy, panel, testy)

    Czujnik psuje się w chwili awaria_od_h (domyślnie na początku okna); ostatni poprawny pomiar to pobór
    budynku z ostatniego kroku przed awarią (przy awarii na początku okna: pobór bazowy).
    Ślad (trace) ma też pobór budynku, który przyjął sterownik, stan sterownika jak w protokole USB
    (normal, safe; dla trybów bez sterownika None) i energię w autobusach na początku kroku.
    Dwa różne zdarzenia:
    - przekroczenie mocy umownej (pobór > limit_przylacza_kw): ładowanie trwa, liczymy energię i czas ponad limitem;
    - wyłączenie (pobór > trip_kw, czyli prąd ponad krotnosc_wylaczenia × In): kończy ładowanie do końca okna.
    Uproszczenie: powyżej progu wyłączenie jest natychmiastowe, poniżej zabezpieczenie nie działa wcale.
    """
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
        room = [(need - e) / dt for e in energy]            # moc, którą pojazd przyjmie w tym kroku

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

        power = [min(pw, r) for pw, r in zip(power, room)]  # stałe podziały: pojazd nie weźmie ponad potrzebę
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
    """Scenariusze doby razem ze scenariuszami awarii czujnika."""
    return {**scenarios(p, "scenariusze"), **scenarios(p, "scenariusze_awarii")}


def table(p: dict | None = None) -> dict:
    """Główna tabela scenariuszy: każdy scenariusz × tryby z MODES (trzy stałe podziały i sterownik)."""
    p = p or load_params()
    out = {}
    for name, sc in scenarios(p, "scenariusze").items():
        out[name] = {m: simulate(m, sc, p).__dict__ for m in MODES}
    return out


def threshold_table(p: dict | None = None) -> dict:
    """Tabela progów: małe przekroczenie mocy umownej (tryby z MODES) i brak sterowania (tryb „bez”)."""
    p = p or load_params()
    out = {}
    for name, sc in scenarios(p, "scenariusze_progowe").items():
        modes = (UNCONTROLLED,) if sc.get("bez_sterowania") else MODES
        out[name] = {m: simulate(m, sc, p).__dict__ for m in modes}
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


def week_building_kw(day: int, clock_h: float, p: dict) -> float:
    """Pobór budynku w bilansie tygodniowym: biuro, a w godzinach warsztatu (tydzien.warsztat_od_h przez
    zajezdnia.skok_warsztatu_h, w dni robocze albo też w weekend) także warsztat."""
    z, w = p["zajezdnia"], p["tydzien"]
    start = w.get("warsztat_od_h")
    if start is None:
        return z["budynek_bazowy_kw"]
    start_day = day if clock_h >= start else (day - 1) % 7      # warsztat po północy zaczął się dzień wcześniej
    on = ((clock_h - start) % 24 < z["skok_warsztatu_h"]
          and (start_day < w["dni_robocze"] or w.get("warsztat_w_weekend", False)))
    return z["budynek_bazowy_kw"] + (z["skok_warsztatu_kw"] if on else 0.0)


def consumption_kwh_km(p: dict, winter: bool | str = False) -> float:
    """Zużycie na kilometr. winter: False = średnio, True = skrajny mróz, albo nazwa sezonu z SEASONS."""
    season = winter if isinstance(winter, str) else ("zima_mroz" if winter else "srednio")
    return p["zajezdnia"][SEASONS[season]]


def simulate_week(p: dict, battery_kwh: float | None = None, winter: bool | str = True, midday: bool = True,
                  friday_midday: bool = True, trace: list | None = None) -> dict:
    """Bilans baterii autobusów w kolejnych tygodniach, krok krok_symulacji_h.

    Liczymy deficyt każdego autobusu, czyli ile energii brakuje mu do pełnej baterii.
    Start: baterie pełne w poniedziałek o 0:00. Budynek: biuro i warsztat (week_building_kw), czujnik działa.
    battery_kwh: użyteczna pojemność baterii; None = bez limitu (do liczenia potrzebnej pojemności).
    winter: jak w consumption_kwh_km (True = skrajny mróz, albo nazwa sezonu).
    Zwraca najgłębszy deficyt w każdym tygodniu i energię, której zabrakło na kursy.
    """
    z, w, c = p["zajezdnia"], p["tydzien"], p["sterownik"]
    dt = p["stanowisko"]["krok_symulacji_h"]
    n, eff = z["autobusy"], z["sprawnosc_ladowania"]
    per_km = consumption_kwh_km(p, winter)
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
    """Najmniejsza użyteczna pojemność baterii na autobus (kWh), przy której tydzień się domyka.

    None, gdy deficyt rośnie z tygodnia na tydzień, czyli weekend nie odrabia strat."""
    d = simulate_week(p, None, winter, midday, friday_midday)["najglebszy_deficyt_kwh"]
    if len(d) > 1 and d[-1] > d[-2] + READY_TOL_KWH:
        return None
    return round(d[-1], 1)


def usable_battery_kwh(p: dict) -> list[float]:
    """Użyteczna pojemność najmniejszej i największej baterii: nominalna × głębokość rozładowania."""
    z = p["zajezdnia"]
    return [round(b * z["glebokosc_rozladowania"], 1) for b in z["bateria_nominalna_kwh"]]


def battery_verdict(required_kwh: float | None, usable: list[float]) -> str:
    """Która bateria wystarcza: 'kazda', 'tylko_najwieksza' albo 'zadna' (także gdy tydzień się nie domyka)."""
    if required_kwh is None or required_kwh > usable[-1] + EPS:
        return "zadna"
    return "kazda" if required_kwh <= usable[0] + EPS else "tylko_najwieksza"


def week_table(p: dict | None = None) -> dict:
    """Potrzebna użyteczna bateria na autobus (kWh) w trzech wariantach przerwy w południe:
    średnio, w typowym tygodniu zimy i w tygodniu skrajnych mrozów (SEASONS).
    wystarcza_bateria porównuje wynik z użyteczną pojemnością prawdziwych autobusów (usable_battery_kwh).
    Bez wyboru wariantu bazowego: to zależy od rozkładu przewoźnika."""
    p = p or load_params()
    usable = usable_battery_kwh(p)
    need = {season: {name: required_battery_kwh(p, season, **flags) for name, flags in WEEK_VARIANTS.items()}
            for season in SEASONS}
    verdict = {season: {name: battery_verdict(kwh, usable) for name, kwh in row.items()}
               for season, row in need.items()}
    return {"uzyteczna_bateria_kwh": usable, **need, "wystarcza_bateria": verdict}


# ---------------------------------------------------------------- trzy ścieżki dla planera

def need_kwh(p: dict, winter: bool | str = False) -> float:
    """Energia z sieci na autobus na dobę: przebieg × zużycie / sprawność ładowania."""
    z = p["zajezdnia"]
    return z["przebieg_km"] * consumption_kwh_km(p, winter) / z["sprawnosc_ladowania"]


def workshop_h_per_day(p: dict) -> float:
    """Ile godzin postoju w roboczej dobie warsztat zabiera ładowaniu (0 bez warsztatu albo gdy pracuje,
    kiedy pojazdy są na kursie)."""
    return sum(b - a for a, b in workshop_window_h(p))


def daily_energy_kwh(p: dict, n_bus: int, window_h: float) -> float:
    """Energia, którą sterownik może oddać autobusom w oknie postoju (nastawa − budynek, limit wyjść).

    Budynek: biuro, a przez workshop_h_per_day godzin postoju także warsztat."""
    z, c = p["zajezdnia"], p["sterownik"]
    free = c["nastawa_kw"] - z["budynek_bazowy_kw"]
    wh = workshop_h_per_day(p)
    cap = n_bus * z["maks_na_wyjscie_kw"]
    return min(free, cap) * (window_h - wh) + max(0.0, min(free - z["skok_warsztatu_kw"], cap)) * wh


def three_paths(p: dict, winter: bool | str = False, n_bus: int | None = None) -> dict:
    """Trzy ścieżki dla planera, bilans doby w oknie noc + południe:

    Budynek: biuro i warsztat w roboczej dobie (daily_energy_kwh).
    1. sterowanie na obecnym przyłączu: ile autobusów domyka dobę (miesci_sie_autobusow), jaki procent
       potrzebnej energii dostają wszystkie (dostarczono_proc) i jaki zostaje zapas,
    2. rozbudowa przyłącza: moc przyłącza, przy której doba się domyka (ten sam zapas do limitu),
    3. bufor bateryjny: ile energii na dobę musi dołożyć bufor przy obecnym przyłączu.
    Bilans tygodniowy (bateria autobusu zamiast bufora) jest w week_table.

    Gdy potrzeba autobusu / okno przekracza maks_na_wyjscie_kw, ograniczeniem jest ładowarka: ani większe
    przyłącze, ani bufor nie domkną doby. Wtedy potrzebne_przylacze_kw i bufor_kwh_na_dobe są None,
    a powod mówi dlaczego (tekst po angielsku, bo trafia do interfejsu).
    """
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

def to_json(data, level: int = 0) -> str:
    """JSON plików generowanych: słownik albo lista bez zagnieżdżonych słowników mieści się w jednej linii
    (jeden krok symulacji albo jeden wynik = jedna linia), reszta i najwyższy poziom mają wcięcia."""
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
    """Zawartość data/expected_results.json: wszystkie tabele rdzenia i wyniki planera dla przypadków."""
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
    """Wyniki planera (sim/planer.py) dla trzech przypadków z params["przypadki"], bez harmonogramu."""
    import planer   # planer importuje ten moduł, więc import tutaj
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
