from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import gridlight_sim as g

REQUIRED = ("pojazdy", "przebieg_km", "zuzycie_kwh_km", "moc_przylacza_kw", "budynek_kw", "przyjazd_h", "wyjazd_h")
INFO_KEYS = ("opis", "do_potwierdzenia")

POSITIVE = ("przebieg_km", "zuzycie_kwh_km", "zuzycie_zima_typowe_kwh_km", "zuzycie_zima_kwh_km",
            "moc_przylacza_kw", "moc_ladowarki_kw", "napiecie_v", "zabezpieczenie_a")
NOT_NEGATIVE = ("budynek_kw", "warsztat_kw")
SHARES = ("glebokosc_rozladowania", "sprawnosc_ladowania")
HOURS = ("przyjazd_h", "wyjazd_h", "warsztat_od_h", "przerwa_od_h", "przerwa_do_h")
WHOLE = ("pojazdy", "dni_robocze")

NO_CONTROLLER = {"staly_podzial_bezpieczny": "s67", "ladowarki_pelna_moc": g.UNCONTROLLED}

REFERENCE_CASE = "autobusy_szkolne"
REFERENCE_PLAN_PATH = g.PARAMS_PATH.parent / "plan_referencyjny.json"


def defaults(p: dict) -> dict:
    z, w = p["zajezdnia"], p["tydzien"]
    return {
        "zuzycie_zima_typowe_kwh_km": None,
        "zuzycie_zima_kwh_km": None,
        "warsztat_kw": 0.0,
        "warsztat_h": z["skok_warsztatu_h"],
        "warsztat_od_h": None,
        "przerwa_od_h": None,
        "przerwa_do_h": None,
        "dni_robocze": w["dni_robocze"],
        "moc_ladowarki_kw": z["maks_na_wyjscie_kw"],
        "bateria_nominalna_kwh": z["bateria_nominalna_kwh"],
        "glebokosc_rozladowania": z["glebokosc_rozladowania"],
        "sprawnosc_ladowania": z["sprawnosc_ladowania"],
        "zabezpieczenie_a": None,
        "napiecie_v": z["napiecie_v"],
    }


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _check_types_and_ranges(x: dict, step_h: float) -> None:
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
    return 24 - x["przyjazd_h"] + x["wyjazd_h"]


def midday_h(x: dict) -> float:
    return 0.0 if x["przerwa_od_h"] is None else x["przerwa_do_h"] - x["przerwa_od_h"]


def to_params(x: dict, p: dict) -> dict:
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


def window_clock(t_h: float, p: dict) -> float:
    w, night = p["tydzien"], p["zajezdnia"]["okno_noc_h"]
    if t_h < night - g.EPS:
        return (w["przyjazd_h"] + t_h) % 24
    return w["przerwa_od_h"] + (t_h - night)


def clock_text(h: float) -> str:
    minutes = round(h * 60) % (24 * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def day_scenario(q: dict, window_h: float) -> dict:
    spans = g.workshop_window_h(q)
    return {"okno_h": window_h, "warsztat": bool(spans), "warsztat_w_oknie_h": spans,
            "pozny_powrot": False, "czujnik": True}


def morning(r: g.Result, q: dict) -> dict:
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
    return g.with_changes(q, {"zajezdnia.potrzeba_kwh_na_autobus": round(g.need_kwh(q, season), 1)})


def schedule(q: dict, scenario: dict) -> list[dict]:
    trace: list = []
    g.simulate("ctl", scenario, q, trace=trace)
    return [{"godzina": clock_text(window_clock(s["t_h"], q)), "budynek_kw": s["budynek_kw"],
             "moc_kw": [round(x, 2) for x in s["moc_kw"]], "pobor_kw": round(s["pobor_kw"], 2)} for s in trace]


def controller_settings(q: dict) -> dict:
    z, c, cs = q["zajezdnia"], q["sterownik"], q["ladowarka"]
    fallback = max(0.0, min(z["maks_na_wyjscie_kw"], (c["nastawa_kw"] - g.worst_building_kw(q)) / z["autobusy"]))
    fallback = math.floor(fallback * 10 + g.EPS) / 10
    start = q["tydzien"]["warsztat_od_h"]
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


def _money(rate, qty):
    return None if rate is None else round(rate * qty)


def _sum(values):
    return None if any(v is None for v in values) else sum(values)


def costs(q: dict, paths: dict, uncontrolled_kw: float) -> dict:
    k, z = q["koszty"], q["zajezdnia"]
    limit = z["limit_przylacza_kw"]
    controller = _sum(list(k["wdrozenie_sterownika"].values()))
    years_months = k["lata_porownania"] * 12
    fixed_rates = k["oplata_stala"]

    threshold = fixed_rates["prog_kw"]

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


def plan(inp: dict, p: dict | None = None, with_schedule: bool = True) -> dict:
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
        battery = g.required_battery_kwh(q, season)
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
    p = p or g.load_params()
    return {name: plan(case, case_params(name, p), with_schedule)
            for name, case in g.scenarios(p, "przypadki").items()}


def reference_plan(p: dict | None = None) -> dict:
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
    except (ValueError, OSError) as err:
        sys.exit(f"Error: {err}")
    print(g.to_json(out))


if __name__ == "__main__":
    main()
