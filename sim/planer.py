"""Planer: jedno wejście dla aplikacji i gotowe ustawienia sterownika.

Użytkownik podaje flotę, przebieg, zużycie, moc przyłącza, pobór budynku i godziny postoju.
plan() zwraca: ile pojazdów jest rano gotowych, ile procent energii dostały, zapas, zimę
(doba i bilans tygodniowy baterii), trzy ścieżki z kosztami i ustawienia sterownika dla tej zajezdni.

Planer nie ma własnej logiki podziału mocy: przelicza wejście na parametry w formacie
data/params.json i woła rdzeń (gridlight_sim). Format wejścia i wyjścia opisuje planner/README.md.

Uruchom: python sim/planer.py                     (trzy przypadki z params.json, JSON)
         python sim/planer.py wejscie.json        (własne wejście, JSON)
         python sim/planer.py --przypadek NAZWA   (jeden przypadek z params.json)
         python sim/planer.py --json > data/plan_referencyjny.json   (odtwarza plik dla strony projektu)

Kolejność w plan(): normalize (sprawdzenie wejścia) → to_params (parametry rdzenia dla tej zajezdni)
→ symulacje rdzenia → costs i controller_settings.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import gridlight_sim as g

REQUIRED = ("pojazdy", "przebieg_km", "zuzycie_kwh_km", "moc_przylacza_kw", "budynek_kw", "przyjazd_h", "wyjazd_h")
INFO_KEYS = ("opis", "do_potwierdzenia")   # pola opisowe przypadków, planer ich nie liczy

# Zakresy pól liczbowych wejścia (sprawdza normalize)
POSITIVE = ("przebieg_km", "zuzycie_kwh_km", "zuzycie_zima_typowe_kwh_km", "zuzycie_zima_kwh_km",
            "moc_przylacza_kw", "moc_ladowarki_kw", "napiecie_v", "zabezpieczenie_a")
NOT_NEGATIVE = ("budynek_kw", "warsztat_kw")
SHARES = ("glebokosc_rozladowania", "sprawnosc_ladowania")                         # 0 < x <= 1
HOURS = ("przyjazd_h", "wyjazd_h", "warsztat_od_h", "przerwa_od_h", "przerwa_do_h")  # godzina zegara
WHOLE = ("pojazdy", "dni_robocze")

# Doba bez sterownika do porównania: nazwa w wyniku → tryb symulacji
NO_CONTROLLER = {"staly_podzial_bezpieczny": "s67", "ladowarki_pelna_moc": g.UNCONTROLLED}

# Plik generowany dla strony projektu (site/): plan przypadku REFERENCE_CASE i warianty z ankiet
REFERENCE_CASE = "autobusy_szkolne"
REFERENCE_PLAN_PATH = g.PARAMS_PATH.parent / "plan_referencyjny.json"


# ---------------------------------------------------------------- wejście

def defaults(p: dict) -> dict:
    """Wartości domyślne pól nieobowiązkowych: zajezdnia referencyjna z params.json."""
    z, w = p["zajezdnia"], p["tydzien"]
    return {
        "zuzycie_zima_typowe_kwh_km": None,     # None = jak zuzycie_kwh_km (np. klimat bez zimy)
        "zuzycie_zima_kwh_km": None,
        "warsztat_kw": 0.0,
        "warsztat_h": z["skok_warsztatu_h"],
        "warsztat_od_h": None,                  # None = od przyjazdu
        "przerwa_od_h": None,                   # None = bez powrotu do zajezdni w południe
        "przerwa_do_h": None,
        "dni_robocze": w["dni_robocze"],
        "moc_ladowarki_kw": z["maks_na_wyjscie_kw"],
        "bateria_nominalna_kwh": z["bateria_nominalna_kwh"],
        "glebokosc_rozladowania": z["glebokosc_rozladowania"],
        "sprawnosc_ladowania": z["sprawnosc_ladowania"],
        "zabezpieczenie_a": None,               # None = najmniejsze typowe, które przenosi moc przyłącza
        "napiecie_v": z["napiecie_v"],
    }


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _check_types_and_ranges(x: dict, step_h: float) -> None:
    """Typy i zakresy pól wejścia. Pola o wartości None (nieobowiązkowe, jeszcze bez wartości) pomijamy."""
    battery = x["bateria_nominalna_kwh"]
    pair = battery if isinstance(battery, list) else [battery, battery]
    if len(pair) != 2 or not all(_number(b) and b > 0 for b in pair) or pair[0] > pair[1]:
        raise ValueError("bateria_nominalna_kwh: must be a number greater than 0 or [smallest, largest]")
    for key, value in x.items():
        if value is None or key == "bateria_nominalna_kwh":
            continue
        if not _number(value):
            raise ValueError(f"{key}: must be a number")
        if key in POSITIVE and value <= 0:
            raise ValueError(f"{key}: must be greater than 0")
        if key in NOT_NEGATIVE and value < 0:
            raise ValueError(f"{key}: must be 0 or more")
        if key in SHARES and not 0 < value <= 1:
            raise ValueError(f"{key}: must be a fraction above 0 and at most 1 (for example 0.9)")
        if key in WHOLE and (value < 1 or int(value) != value):
            raise ValueError(f"{key}: must be a whole number, 1 or more")
        if key in HOURS and not 0 <= value < 24:
            raise ValueError(f"{key}: must be an hour from 0 to below 24")
        if key == "warsztat_h" and not 0 <= value <= 24:
            raise ValueError("warsztat_h: must be from 0 to 24 hours")
        if key in HOURS + ("warsztat_h",) and abs(value / step_h - round(value / step_h)) > g.EPS:
            raise ValueError(f"{key}: must be on the {round(step_h * 60)}-minute grid (simulation step)")


def normalize(inp: dict, p: dict) -> dict:
    """Wejście uzupełnione wartościami domyślnymi i sprawdzone. ValueError z opisem, gdy coś się nie zgadza.
    Opisy są po angielsku, jak ostrzeżenia, bo trafiają do interfejsu, i zaczynają się od nazwy pola."""
    if not isinstance(inp, dict):
        raise ValueError("input: must be an object with the planner fields (format in planner/README.md)")
    missing = [k for k in REQUIRED if inp.get(k) is None]
    if missing:
        raise ValueError(f"missing fields: {', '.join(missing)}")
    known = set(REQUIRED) | set(defaults(p)) | set(INFO_KEYS)
    unknown = sorted(set(inp) - known)
    if unknown:
        raise ValueError(f"unknown fields: {', '.join(unknown)}")
    x = {**defaults(p), **{k: v for k, v in inp.items() if k not in INFO_KEYS}}
    _check_types_and_ranges(x, p["stanowisko"]["krok_symulacji_h"])

    for key in ("zuzycie_zima_typowe_kwh_km", "zuzycie_zima_kwh_km"):
        if x[key] is None:
            x[key] = x["zuzycie_kwh_km"]
    if x["warsztat_od_h"] is None:
        x["warsztat_od_h"] = x["przyjazd_h"]
    if not isinstance(x["bateria_nominalna_kwh"], list):
        x["bateria_nominalna_kwh"] = [x["bateria_nominalna_kwh"]] * 2
    amps = x["moc_przylacza_kw"] * 1000 / (math.sqrt(3) * x["napiecie_v"])
    if x["zabezpieczenie_a"] is None:
        x["zabezpieczenie_a"] = next((a for a in p["planer"]["typowe_zabezpieczenia_a"] if a >= amps - g.EPS), None)
        if x["zabezpieczenie_a"] is None:
            raise ValueError("zabezpieczenie_a: required, the connection power is above the standard protection ratings")
    elif x["zabezpieczenie_a"] < amps - g.EPS:
        raise ValueError(f"zabezpieczenie_a: lower than the current at the connection power ({amps:.1f} A)")
    headroom = p["zajezdnia"]["limit_przylacza_kw"] - p["sterownik"]["nastawa_kw"]
    if x["moc_przylacza_kw"] <= headroom:
        raise ValueError(f"moc_przylacza_kw: must be greater than the controller headroom below the limit ({headroom} kW)")

    midday = (x["przerwa_od_h"], x["przerwa_do_h"])
    if (midday[0] is None) != (midday[1] is None):
        raise ValueError("przerwa_od_h, przerwa_do_h: give both or neither")
    if midday[0] is not None and not x["wyjazd_h"] < midday[0] < midday[1] < x["przyjazd_h"]:
        raise ValueError("przerwa_od_h, przerwa_do_h: must satisfy wyjazd_h < przerwa_od_h < przerwa_do_h < przyjazd_h")
    if not x["wyjazd_h"] < x["przyjazd_h"]:
        raise ValueError("wyjazd_h, przyjazd_h: routes run during the day, so wyjazd_h < przyjazd_h")
    if x["dni_robocze"] > 7:
        raise ValueError("dni_robocze: must be from 1 to 7")
    return x


def night_h(x: dict) -> float:
    """Postój nocny w godzinach (przez północ)."""
    return 24 - x["przyjazd_h"] + x["wyjazd_h"]


def midday_h(x: dict) -> float:
    """Przerwa w południe w zajezdni w godzinach (0 bez przerwy)."""
    return 0.0 if x["przerwa_od_h"] is None else x["przerwa_do_h"] - x["przerwa_od_h"]


def to_params(x: dict, p: dict) -> dict:
    """Parametry rdzenia (format data/params.json) dla zajezdni z wejścia planera.

    Nastawa zachowuje zapas do limitu z zajezdni referencyjnej (40 − 38 = 2 kW), tak jak w sensitivity.py.
    Historia profilu w trybie bezpiecznym: godziny postoju, w których pracuje warsztat (g.workshop_window_h)."""
    z, c = p["zajezdnia"], p["sterownik"]
    headroom = z["limit_przylacza_kw"] - c["nastawa_kw"]
    night, midday = night_h(x), midday_h(x)
    has_workshop = x["warsztat_kw"] > 0 and x["warsztat_h"] > 0
    no_break = x["przerwa_od_h"] is None
    q = g.with_changes(p, {
        "zajezdnia.autobusy": x["pojazdy"],
        "zajezdnia.przebieg_km": x["przebieg_km"],
        "zajezdnia.zuzycie_kwh_km": x["zuzycie_kwh_km"],
        "zajezdnia.zuzycie_zima_typowe_kwh_km": x["zuzycie_zima_typowe_kwh_km"],
        "zajezdnia.zuzycie_zima_kwh_km": x["zuzycie_zima_kwh_km"],
        "zajezdnia.limit_przylacza_kw": x["moc_przylacza_kw"],
        "zajezdnia.zabezpieczenie_przedlicznikowe_a": x["zabezpieczenie_a"],
        "zajezdnia.napiecie_v": x["napiecie_v"],
        "zajezdnia.budynek_bazowy_kw": x["budynek_kw"],
        "zajezdnia.skok_warsztatu_kw": x["warsztat_kw"],
        "zajezdnia.skok_warsztatu_h": x["warsztat_h"],
        "zajezdnia.maks_na_wyjscie_kw": x["moc_ladowarki_kw"],
        "zajezdnia.bateria_nominalna_kwh": x["bateria_nominalna_kwh"],
        "zajezdnia.glebokosc_rozladowania": x["glebokosc_rozladowania"],
        "zajezdnia.sprawnosc_ladowania": x["sprawnosc_ladowania"],
        "zajezdnia.okno_noc_h": night,
        "zajezdnia.okno_noc_i_poludnie_h": night + midday,
        "sterownik.nastawa_kw": x["moc_przylacza_kw"] - headroom,
        "tydzien.wyjazd_h": x["wyjazd_h"],
        "tydzien.przyjazd_h": x["przyjazd_h"],
        "tydzien.przerwa_od_h": x["wyjazd_h"] if no_break else x["przerwa_od_h"],
        "tydzien.przerwa_do_h": x["wyjazd_h"] if no_break else x["przerwa_do_h"],
        "tydzien.dni_robocze": x["dni_robocze"],
        "tydzien.warsztat_od_h": x["warsztat_od_h"] if has_workshop else None,
    })
    q["zajezdnia"]["potrzeba_kwh_na_autobus"] = round(g.need_kwh(q), 1)
    q["sterownik"]["historia_warsztatu_h"] = g.workshop_window_h(q)
    return q


# ---------------------------------------------------------------- doba

def window_clock(t_h: float, p: dict) -> float:
    """Godzina zegarowa kroku okna ładowania: najpierw noc od przyjazdu, potem przerwa w południe."""
    w, night = p["tydzien"], p["zajezdnia"]["okno_noc_h"]
    if t_h < night - g.EPS:
        return (w["przyjazd_h"] + t_h) % 24
    return w["przerwa_od_h"] + (t_h - night)


def clock_text(h: float) -> str:
    """Godzina zegara jako tekst GG:MM."""
    minutes = round(h * 60) % (24 * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def day_scenario(q: dict, window_h: float) -> dict:
    """Robocza doba: warsztat w swoich godzinach (jeśli wypada w postoju), czujnik działa, wszyscy wracają na czas."""
    spans = g.workshop_window_h(q)          # przedziały poza oknem (np. południe przy samej nocy) nie grają roli
    return {"okno_h": window_h, "warsztat": bool(spans), "warsztat_w_oknie_h": spans,
            "pozny_powrot": False, "czujnik": True}


def morning(r: g.Result, q: dict) -> dict:
    """Wynik doby w języku planera."""
    z = q["zajezdnia"]
    return {
        "gotowe": r.ready,
        "pojazdy": z["autobusy"],
        "dostarczono_proc": r.dostarczono_proc,
        "brak_kwh": r.short_kwh,
        "potrzeba_kwh_na_pojazd": z["potrzeba_kwh_na_autobus"],
        "szczyt_kw": r.peak_kw,
        "przekroczenie_h": r.przekroczenie_h,
        "przekroczenie_kwh": r.przekroczenie_kwh,
        "wylaczenie": r.trip,
    }


def season_params(q: dict, season: str) -> dict:
    """Parametry doby z potrzebą energii liczoną dla sezonu (SEASONS)."""
    return g.with_changes(q, {"zajezdnia.potrzeba_kwh_na_autobus": round(g.need_kwh(q, season), 1)})


def schedule(q: dict, scenario: dict) -> list[dict]:
    """Harmonogram doby co krok symulacji: godzina, budynek, moc na pojazd, pobór zajezdni."""
    trace: list = []
    g.simulate("ctl", scenario, q, trace=trace)
    return [{"godzina": clock_text(window_clock(s["t_h"], q)), "budynek_kw": s["budynek_kw"],
             "moc_kw": [round(x, 2) for x in s["moc_kw"]], "pobor_kw": round(s["pobor_kw"], 2)} for s in trace]


# ---------------------------------------------------------------- ustawienia sterownika

def controller_settings(q: dict) -> dict:
    """Gotowe ustawienia sterownika dla tej zajezdni.

    moc_awaryjna_na_ladowarke_kw: stały podział, gdy sterownik nie działa (fw_fallback na stanowisku,
    TxDefaultProfile w ładowarkach z OCPP): (nastawa − biuro − warsztat) / pojazdy, nie więcej niż ładowarka.
    Ładowarka trzyma ten limit sama, więc zajezdnia nie przekroczy nastawy nawet przy najgorszym poborze budynku."""
    z, c, cs = q["zajezdnia"], q["sterownik"], q["ladowarka"]
    fallback = max(0.0, min(z["maks_na_wyjscie_kw"], (c["nastawa_kw"] - g.worst_building_kw(q)) / z["autobusy"]))
    fallback = math.floor(fallback * 10 + g.EPS) / 10          # w dół, do 0,1 kW
    start = q["tydzien"]["warsztat_od_h"]                       # godziny warsztatu na zegarze, jak w wejściu
    hist = [] if start is None else [[clock_text(start), clock_text(start + z["skok_warsztatu_h"])]]
    out = {
        "nastawa_kw": c["nastawa_kw"],
        "limit_przylacza_kw": z["limit_przylacza_kw"],
        "zapas_do_limitu_kw": z["limit_przylacza_kw"] - c["nastawa_kw"],
        "moc_ladowarki_kw": z["maks_na_wyjscie_kw"],
        "moc_awaryjna_na_ladowarke_kw": fallback,
        "moc_awaryjna_a_na_faze": round(g.current_a(fallback, q), 1),
        "tryb_bezpieczny": c["tryb_bezpieczny"],
        "margines_bezpieczny_kw": c["margines_bezpieczny_kw"],
        "historia_dni": c["historia_dni"],
        "oczekiwane_godziny_warsztatu": hist,
        "przetrzymanie_odczytu_s": c["przetrzymanie_odczytu_s"],
        "ocpp_tx_default_profile": {
            "connectorId": 0,
            "csChargingProfiles": {
                "chargingProfileId": 1,
                "stackLevel": 0,
                "chargingProfilePurpose": "TxDefaultProfile",
                "chargingProfileKind": "Relative",
                "chargingSchedule": {
                    "chargingRateUnit": cs["jednostka_profilu"],
                    "chargingSchedulePeriod": [{"startPeriod": 0, "limit": round(fallback * 1000)}],
                },
            },
        },
        "ostrzezenia": [],
    }
    if fallback <= g.EPS:
        out["ostrzezenia"].append("worst-case building load leaves no power for the chargers in safe mode")
    return out


# ---------------------------------------------------------------- koszty

def _money(rate, qty):
    """Kwota = stawka × ilość; None, gdy stawki jeszcze nie ma."""
    return None if rate is None else round(rate * qty)


def _sum(values):
    """Suma kwot; None, gdy którejś brakuje."""
    return None if any(v is None for v in values) else sum(values)


def costs(q: dict, paths: dict, uncontrolled_kw: float) -> dict:
    """Koszty ścieżek: ilości zawsze, kwoty tylko gdy params["koszty"] ma stawki (null = brak stawki).

    sterowanie                  sterownik GridLight na obecnym przyłączu
    przylacze_ze_sterownikiem   sterownik + rozbudowa przyłącza do potrzebne_przylacze_kw (gdy sterowanie nie wystarcza)
    bufor_ze_sterownikiem       sterownik + magazyn, który dokłada bufor_kwh_na_dobe
    przylacze_bez_sterownika    przyłącze na pełną moc ładowarek i najgorszy pobór budynku, bez sterownika
    Dotacja (warianty z koszty.dotacje) obniża nakłady inwestycyjne, nie opłaty stałe.

    Opłaty stałe to różnica między nową a obecną mocą umowną, a nie sam przyrost razy stawka: powyżej
    koszty.oplata_stala.prog_kw (inna grupa taryfowa) wyższa stawka dotyczy całej mocy umownej."""
    k, z = q["koszty"], q["zajezdnia"]
    limit = z["limit_przylacza_kw"]
    controller = _sum(list(k["wdrozenie_sterownika"].values()))
    years_months = k["lata_porownania"] * 12
    fixed_rates = k["oplata_stala"]

    threshold = fixed_rates["prog_kw"]                  # None = progu (taryfy) dla tej zajezdni nie mamy

    def above_threshold(kw):
        return kw > threshold + g.EPS

    def fixed_monthly(kw):
        if threshold is None:
            return None
        rate = fixed_rates["powyzej_progu_zl_za_kw_mies" if above_threshold(kw) else "do_progu_zl_za_kw_mies"]
        return None if rate is None else rate * kw

    def connection(kw_needed):
        extra = max(0, kw_needed - limit)
        before, after = fixed_monthly(limit), fixed_monthly(limit + extra)
        fixed = None if before is None or after is None else round((after - before) * years_months)
        return extra, _money(k["przylacze_zl_za_kw"], extra), fixed

    def group_change(kw_needed):
        if threshold is None:
            return None
        return above_threshold(max(limit, kw_needed)) and not above_threshold(limit)

    def option(capex, fixed, **qty):
        subsidised = {f"{round(s * 100)}%": None if capex is None or fixed is None
                      else round(capex * (1 - s) + fixed) for s in k["dotacje"]}
        return {**qty, "naklady_zl": capex, "oplaty_stale_zl": fixed, "razem_po_dotacji_zl": subsidised}

    out = {"waluta": k["waluta"], "lata_porownania": k["lata_porownania"],
           "wdrozenie_sterownika_zl": controller,
           "ladowarki_zl": _money(k["ladowarka_szt"], z["autobusy"])}
    for season, path in paths.items():
        rows = {"sterowanie": option(controller, 0, domyka_dobe=path["miesci_sie_autobusow"] >= path["autobusy"])}
        if path["potrzebne_przylacze_kw"] is None:
            rows["przylacze_ze_sterownikiem"] = rows["bufor_ze_sterownikiem"] = None
        else:
            extra, capex, fixed = connection(path["potrzebne_przylacze_kw"])
            rows["przylacze_ze_sterownikiem"] = option(
                _sum([controller, capex]), fixed, przyrost_kw=extra,
                zmiana_grupy_taryfowej=group_change(path["potrzebne_przylacze_kw"]))
            buffer_kwh = round(path["bufor_kwh_na_dobe"] / k["bufor_glebokosc_rozladowania"], 1)
            rows["bufor_ze_sterownikiem"] = option(_sum([controller, _money(k["bufor_zl_za_kwh"], buffer_kwh)]), 0,
                                                   bufor_nominalny_kwh=buffer_kwh)
        full_kw = math.ceil(uncontrolled_kw - g.EPS)
        extra, capex, fixed = connection(full_kw)
        rows["przylacze_bez_sterownika"] = option(capex, fixed, przylacze_kw=full_kw, przyrost_kw=extra,
                                                  zmiana_grupy_taryfowej=group_change(full_kw))
        out[season] = rows
    return out


# ---------------------------------------------------------------- plan

def plan(inp: dict, p: dict | None = None, with_schedule: bool = True) -> dict:
    """Jedno wejście planera → wszystko, czego potrzebuje aplikacja (format w planner/README.md)."""
    p = p or g.load_params()
    x = normalize(inp, p)
    q = to_params(x, p)
    z = q["zajezdnia"]
    day = day_scenario(q, z["okno_noc_i_poludnie_h"])
    night_only = day_scenario(q, z["okno_noc_h"])
    paths = {season: g.three_paths(q, season) for season in g.SEASONS}
    usable = g.usable_battery_kwh(q)

    winter = {}
    for season in ("zima_typowa", "zima_mroz"):
        battery = g.required_battery_kwh(q, season)     # bez przerwy w wejściu tydzień q też jej nie ma
        winter[season] = {
            "zuzycie_kwh_km": g.consumption_kwh_km(q, season),
            "rano": morning(g.simulate("ctl", day, season_params(q, season)), season_params(q, season)),
            "bateria_tygodniowa_kwh": battery,
            "wystarcza_bateria": g.battery_verdict(battery, usable),
        }

    uncontrolled_kw = g.worst_building_kw(q) + z["autobusy"] * z["maks_na_wyjscie_kw"]
    out = {
        "wejscie": x,
        "okno_h": {"noc": z["okno_noc_h"], "noc_i_poludnie": z["okno_noc_i_poludnie_h"]},
        "rano": morning(g.simulate("ctl", day, q), q),
        "tylko_noc": morning(g.simulate("ctl", night_only, q), q),
        "zapas": {
            "kwh_na_dobe": paths["srednio"]["zapas_kwh_na_dobe"],
            "proc_potrzeby": round(100 * paths["srednio"]["zapas_kwh_na_dobe"]
                                   / (z["autobusy"] * g.need_kwh(q)), 1),
        },
        "zima": {"uzyteczna_bateria_kwh": usable, **winter},
        "bez_sterownika": {name: morning(g.simulate(mode, day, q), q) for name, mode in NO_CONTROLLER.items()},
        "przylacze": {**g.protection_values(q), "zabezpieczenie_a": x["zabezpieczenie_a"],
                      "przylacze_bez_sterownika_kw": uncontrolled_kw},
        "sciezki": paths,
        "koszty": costs(q, paths, uncontrolled_kw),
        "ustawienia_sterownika": controller_settings(q),
    }
    if with_schedule:
        out["harmonogram"] = schedule(q, day)
    return out


def case_params(name: str, p: dict) -> dict:
    """Parametry dla przypadku z params["przypadki"]. Przypadki z koszty.przypadki_bez_kwot (inny kraj,
    inna taryfa) dostają puste stawki, więc planer podaje dla nich same ilości, bez kwot w PLN."""
    k = p["koszty"]
    if name not in k.get("przypadki_bez_kwot", []):
        return p
    return g.with_changes(p, {
        "koszty.wdrozenie_sterownika": {part: None for part in k["wdrozenie_sterownika"]},
        "koszty.ladowarka_szt": None,
        "koszty.przylacze_zl_za_kw": None,
        "koszty.oplata_stala.prog_kw": None,
        "koszty.oplata_stala.do_progu_zl_za_kw_mies": None,
        "koszty.oplata_stala.powyzej_progu_zl_za_kw_mies": None,
        "koszty.bufor_zl_za_kwh": None,
    })


def cases(p: dict | None = None, with_schedule: bool = False) -> dict:
    """Wyniki planera dla przypadków z params["przypadki"]."""
    p = p or g.load_params()
    return {name: plan(case, case_params(name, p), with_schedule)
            for name, case in g.scenarios(p, "przypadki").items()}


def reference_plan(p: dict | None = None) -> dict:
    """Zawartość data/plan_referencyjny.json: wyniki planera, z których strona projektu (site/) bierze liczby.

    plan: przypadek zajezdni referencyjnej (REFERENCE_CASE), bez harmonogramu. przebieg_z_ankiet: ten sam
    przypadek z dziennym przebiegiem z ankiet (oba końce zakresu ankiety.przebieg_autobusu_szkolnego_km),
    bo autobusy szkolne w ankietach jeżdżą więcej, niż zakłada zajezdnia referencyjna."""
    p = p or g.load_params()
    case = g.scenarios(p, "przypadki")[REFERENCE_CASE]
    return {
        "_opis": ("PLIK GENEROWANY, nie edytuj ręcznie. Odtwórz: python sim/planer.py --json > "
                  "data/plan_referencyjny.json (z katalogu repo). Wyniki planera dla strony projektu (site/). "
                  "plan: przypadek z pola przypadek (zajezdnia referencyjna) w formacie wyjścia planera "
                  "(planner/README.md), bez harmonogramu. przebieg_z_ankiet: ten sam przypadek z dziennym "
                  "przebiegiem z ankiet (params.json, ankiety.przebieg_autobusu_szkolnego_km, oba końce zakresu). "
                  "Kwoty w koszty są null, dopóki params.json nie ma stawek w sekcji koszty."),
        "przypadek": REFERENCE_CASE,
        "plan": plan(case, p, with_schedule=False),
        "przebieg_z_ankiet": [{"przebieg_km": km, "plan": plan({**case, "przebieg_km": km}, p, with_schedule=False)}
                              for km in p["ankiety"]["przebieg_autobusu_szkolnego_km"]],
    }


def main() -> None:
    args = sys.argv[1:]
    p = g.load_params()
    names = g.scenarios(p, "przypadki")
    try:
        if not args:
            out = cases(p)
        elif args[0] == "--json":
            out = reference_plan(p)
        elif args[0] == "--przypadek":
            if args[1:2] and args[1] in names:
                out = plan(names[args[1]], case_params(args[1], p))
            else:
                sys.exit(f"Error: give a case name, one of: {', '.join(names)}")
        else:
            out = plan(json.loads(Path(args[0]).read_text(encoding="utf-8")), p)
    except (ValueError, OSError) as err:        # złe wejście, zły JSON albo brak pliku
        sys.exit(f"Error: {err}")
    print(g.to_json(out))


if __name__ == "__main__":
    main()
