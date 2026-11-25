"""Planer: jedno wejście dla aplikacji i gotowe ustawienia sterownika.

Użytkownik podaje flotę, przebieg, zużycie, moc przyłącza, pobór budynku i godziny postoju.
plan() zwraca: ile pojazdów jest rano gotowych, ile procent energii dostały, zapas, zimę
(doba i bilans tygodniowy baterii), trzy ścieżki z kosztami i ustawienia sterownika dla tej zajezdni.

Planer nie ma własnej logiki podziału mocy: przelicza wejście na parametry w formacie
data/params.json i woła rdzeń (gridlight_sim). Format wejścia i wyjścia opisuje planner/README.md.

Uruchom: python sim/planer.py                     (trzy przypadki z params.json, JSON)
         python sim/planer.py wejscie.json        (własne wejście, JSON)
         python sim/planer.py --przypadek NAZWA   (jeden przypadek z params.json)
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import gridlight_sim as g

REQUIRED = ("pojazdy", "przebieg_km", "zuzycie_kwh_km", "moc_przylacza_kw", "budynek_kw", "przyjazd_h", "wyjazd_h")
INFO_KEYS = ("opis", "do_potwierdzenia")   # pola opisowe przypadków, planer ich nie liczy

# Doba w planerze: tryb sterownika i tryby bez sterownika do porównania
NO_CONTROLLER = {"staly_podzial_bezpieczny": "s67", "ladowarki_pelna_moc": g.UNCONTROLLED}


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


def normalize(inp: dict, p: dict) -> dict:
    """Wejście uzupełnione wartościami domyślnymi i sprawdzone. ValueError z opisem, gdy coś się nie zgadza."""
    missing = [k for k in REQUIRED if inp.get(k) is None]
    if missing:
        raise ValueError(f"brak pól: {', '.join(missing)}")
    known = set(REQUIRED) | set(defaults(p)) | set(INFO_KEYS)
    unknown = sorted(set(inp) - known)
    if unknown:
        raise ValueError(f"nieznane pola: {', '.join(unknown)}")
    x = {**defaults(p), **{k: v for k, v in inp.items() if k not in INFO_KEYS}}
    for key in ("zuzycie_zima_typowe_kwh_km", "zuzycie_zima_kwh_km"):
        if x[key] is None:
            x[key] = x["zuzycie_kwh_km"]
    if x["warsztat_od_h"] is None:
        x["warsztat_od_h"] = x["przyjazd_h"]
    if isinstance(x["bateria_nominalna_kwh"], (int, float)):
        x["bateria_nominalna_kwh"] = [x["bateria_nominalna_kwh"]] * 2
    if x["zabezpieczenie_a"] is None:
        amps = x["moc_przylacza_kw"] * 1000 / (math.sqrt(3) * x["napiecie_v"])
        x["zabezpieczenie_a"] = next((a for a in p["planer"]["typowe_zabezpieczenia_a"] if a >= amps - g.EPS), None)
        if x["zabezpieczenie_a"] is None:
            raise ValueError("moc przyłącza ponad typowe zabezpieczenia, podaj zabezpieczenie_a")

    if x["pojazdy"] < 1 or int(x["pojazdy"]) != x["pojazdy"]:
        raise ValueError("pojazdy: liczba całkowita od 1")
    for key in ("przyjazd_h", "wyjazd_h", "warsztat_od_h"):
        if not 0 <= x[key] < 24:
            raise ValueError(f"{key}: godzina od 0 do 24")
    midday = (x["przerwa_od_h"], x["przerwa_do_h"])
    if (midday[0] is None) != (midday[1] is None):
        raise ValueError("przerwa_od_h i przerwa_do_h: obie albo żadna")
    if midday[0] is not None and not x["wyjazd_h"] < midday[0] < midday[1] < x["przyjazd_h"]:
        raise ValueError("godziny: wymagane wyjazd_h < przerwa_od_h < przerwa_do_h < przyjazd_h")
    if not x["wyjazd_h"] < x["przyjazd_h"]:
        raise ValueError("godziny: kursy w ciągu dnia, wyjazd_h < przyjazd_h")
    if not 1 <= x["dni_robocze"] <= 7:
        raise ValueError("dni_robocze: od 1 do 7")
    return x


def night_h(x: dict) -> float:
    return 24 - x["przyjazd_h"] + x["wyjazd_h"]


def midday_h(x: dict) -> float:
    return 0.0 if x["przerwa_od_h"] is None else x["przerwa_do_h"] - x["przerwa_od_h"]


def workshop_offset_h(x: dict) -> float:
    """Początek warsztatu w godzinach od przyjazdu (oś okna ładowania: 0 = przyjazd)."""
    return (x["warsztat_od_h"] - x["przyjazd_h"]) % 24


def to_params(x: dict, p: dict) -> dict:
    """Parametry rdzenia (format data/params.json) dla zajezdni z wejścia planera.

    Nastawa zachowuje zapas do limitu z zajezdni referencyjnej (40 − 38 = 2 kW), tak jak w sensitivity.py.
    Historia profilu w trybie bezpiecznym: warsztat w swoich godzinach (albo brak warsztatu)."""
    z, c = p["zajezdnia"], p["sterownik"]
    headroom = z["limit_przylacza_kw"] - c["nastawa_kw"]
    night, midday = night_h(x), midday_h(x)
    has_workshop = x["warsztat_kw"] > 0
    start = workshop_offset_h(x)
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
        "sterownik.historia_warsztatu_h": [[start, start + x["warsztat_h"]]] if has_workshop else [],
        "tydzien.wyjazd_h": x["wyjazd_h"],
        "tydzien.przyjazd_h": x["przyjazd_h"],
        "tydzien.przerwa_od_h": x["wyjazd_h"] if no_break else x["przerwa_od_h"],
        "tydzien.przerwa_do_h": x["wyjazd_h"] if no_break else x["przerwa_do_h"],
        "tydzien.dni_robocze": x["dni_robocze"],
        "tydzien.warsztat_od_h": x["warsztat_od_h"] if has_workshop else None,
    })
    q["zajezdnia"]["potrzeba_kwh_na_autobus"] = round(g.need_kwh(q), 1)
    return q


# ---------------------------------------------------------------- doba

def window_clock(t_h: float, p: dict) -> float:
    """Godzina zegarowa kroku okna ładowania: najpierw noc od przyjazdu, potem przerwa w południe."""
    w, night = p["tydzien"], p["zajezdnia"]["okno_noc_h"]
    if t_h < night - g.EPS:
        return (w["przyjazd_h"] + t_h) % 24
    return w["przerwa_od_h"] + (t_h - night)


def clock_text(h: float) -> str:
    minutes = round(h * 60) % (24 * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def day_scenario(q: dict, window_h: float) -> dict:
    """Robocza doba: warsztat w swoich godzinach (jeśli jest), czujnik działa, wszyscy wracają na czas."""
    has_workshop = q["zajezdnia"]["skok_warsztatu_kw"] > 0
    start = q["sterownik"]["historia_warsztatu_h"][0][0] if has_workshop else 0
    return {"okno_h": window_h, "warsztat": has_workshop, "warsztat_od_h": start,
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
    w = q["tydzien"]
    hist = [[clock_text((w["przyjazd_h"] + a) % 24), clock_text((w["przyjazd_h"] + b) % 24)]
            for a, b in c["historia_warsztatu_h"]]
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
    return None if rate is None else round(rate * qty)


def _sum(values):
    return None if any(v is None for v in values) else sum(values)


def costs(q: dict, paths: dict, uncontrolled_kw: float) -> dict:
    """Koszty ścieżek: ilości zawsze, kwoty tylko gdy params["koszty"] ma stawki (null = brak stawki).

    sterowanie                  sterownik GridLight na obecnym przyłączu
    przylacze_ze_sterownikiem   sterownik + rozbudowa przyłącza do potrzebne_przylacze_kw (gdy sterowanie nie wystarcza)
    bufor_ze_sterownikiem       sterownik + magazyn, który dokłada bufor_kwh_na_dobe
    przylacze_bez_sterownika    przyłącze na pełną moc ładowarek i najgorszy pobór budynku, bez sterownika
    Dotacja (warianty z koszty.dotacje) obniża nakłady inwestycyjne, nie opłaty stałe."""
    k, z = q["koszty"], q["zajezdnia"]
    limit = z["limit_przylacza_kw"]
    controller = _sum(list(k["wdrozenie_sterownika"].values()))
    years_months = k["lata_porownania"] * 12

    def connection(kw_needed):
        extra = max(0, kw_needed - limit)
        return extra, _money(k["przylacze_zl_za_kw"], extra), _money(k["oplata_stala_zl_za_kw_mies"], extra * years_months)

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
            rows["przylacze_ze_sterownikiem"] = option(_sum([controller, capex]), fixed, przyrost_kw=extra)
            buffer_kwh = round(path["bufor_kwh_na_dobe"] / k["bufor_glebokosc_rozladowania"], 1)
            rows["bufor_ze_sterownikiem"] = option(_sum([controller, _money(k["bufor_zl_za_kwh"], buffer_kwh)]), 0,
                                                   bufor_nominalny_kwh=buffer_kwh)
        extra, capex, fixed = connection(math.ceil(uncontrolled_kw - g.EPS))
        rows["przylacze_bez_sterownika"] = option(capex, fixed, przylacze_kw=math.ceil(uncontrolled_kw - g.EPS),
                                                  przyrost_kw=extra)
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
    week_flags = g.WEEK_VARIANTS["przerwa_codziennie" if x["przerwa_od_h"] is not None else "bez_przerwy"]

    winter = {}
    for season in ("zima_typowa", "zima_mroz"):
        battery = g.required_battery_kwh(q, season, **week_flags)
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
        "bez_sterownika": {name: morning(g.simulate(mode, {**day, "bez_sterowania": True}, q), q)
                           for name, mode in NO_CONTROLLER.items()},
        "przylacze": {**g.protection_values(q), "zabezpieczenie_a": x["zabezpieczenie_a"],
                      "przylacze_bez_sterownika_kw": uncontrolled_kw},
        "sciezki": paths,
        "koszty": costs(q, paths, uncontrolled_kw),
        "ustawienia_sterownika": controller_settings(q),
    }
    if with_schedule:
        out["harmonogram"] = schedule(q, day)
    return out


def cases(p: dict | None = None, with_schedule: bool = False) -> dict:
    """Wyniki planera dla przypadków z params["przypadki"]."""
    p = p or g.load_params()
    return {name: plan(case, p, with_schedule) for name, case in g.scenarios(p, "przypadki").items()}


def main() -> None:
    args = sys.argv[1:]
    p = g.load_params()
    if not args:
        out = cases(p)
    elif args[0] == "--przypadek":
        out = plan(p["przypadki"][args[1]], p)
    else:
        out = plan(json.loads(Path(args[0]).read_text(encoding="utf-8")), p)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
