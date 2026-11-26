"""Przebiegi do trybu demo panelu na żywo: symulacja krok po kroku dla scenariuszy z
params["scenariusze_demo"] (zwykła noc, warsztat, awaria czujnika), zanim stanowisko będzie gotowe.

Każdy scenariusz to jeden plik data/demo/<nazwa>.json z trybami ctl (sterownik), s67 (bezpieczny stały
podział) i s10 (stały 3×10 kW). Format opisuje controller/README.md. Pliki generuje tylko ten skrypt;
test sprawdza, że są zgodne z rdzeniem.

Ten sam skrypt zapisuje data/profil_budynku.json: profil godzinowy budynku, który laptop na stanowisku
wczytuje do trybu bezpiecznego (decyzja z 25.11), bo na stanowisku nie ma 7 dni historii.

Uruchom: python sim/demo.py    (zapisuje data/demo/*.json i data/profil_budynku.json)
"""
from __future__ import annotations

import gridlight_sim as g
import planer

DEMO_DIR = g.PARAMS_PATH.parent / "demo"
PROFILE_PATH = g.PARAMS_PATH.parent / "profil_budynku.json"
DEMO_MODES = ("ctl", "s67", "s10")


def steps(mode: str, scenario: dict, p: dict) -> tuple[dict, list[dict]]:
    """Wynik doby i kroki symulacji w jednostkach zajezdni (kW, kWh) i stanowiska (A)."""
    trace: list = []
    result = g.simulate(mode, scenario, p, trace=trace)
    scale = p["stanowisko"]["skala_kw_na_amper"]
    out = []
    for s in trace:
        alarm = s["stan"] == "safe" or s["przekroczenie"] or s["wylaczenie"]
        out.append({
            "t_h": s["t_h"],
            "godzina": planer.clock_text(planer.window_clock(s["t_h"], p)),
            "stan": "tripped" if s["wylaczenie"] else s["stan"],
            "alarm": alarm,
            "budynek_kw": s["budynek_kw"],
            "budynek_przyjety_kw": s["budynek_przyjety_kw"],
            "obecne": s["obecne"],
            "moc_kw": [round(x, 3) for x in s["moc_kw"]],
            "energia_kwh": [round(x, 2) for x in s["energia_kwh"]],
            "pobor_kw": round(s["pobor_kw"], 3),
            "pobor_a": round(s["pobor_kw"] / scale, 4),
            "przekroczenie": s["przekroczenie"],
            "wylaczenie": s["wylaczenie"],
        })
    return result.__dict__, out


def demo(name: str, p: dict | None = None) -> dict:
    """Zawartość pliku data/demo/<nazwa>.json dla scenariusza z params["scenariusze_demo"]."""
    p = p or g.load_params()
    z, c = p["zajezdnia"], p["sterownik"]
    scenario = p["scenariusze_demo"][name]
    return {
        "_opis": ("PLIK GENEROWANY, nie edytuj ręcznie. Odtwórz: python sim/demo.py. Przebieg demo dla panelu "
                  "na żywo, jeden krok symulacji w jednej linii. Kroki co krok_h godzin od przyjazdu; "
                  "godzina: czas zegarowy (po nocy skok do przerwy w południe). stan: normal / safe (sterownik), "
                  "tripped (wyłączenie), null w trybach bez sterownika. budynek_przyjety_kw: pobór budynku, "
                  "który przyjął sterownik (w trybie safe z profilu). energia_kwh: energia w pojazdach na początku "
                  "kroku. pobor_a: pobór w amperach stanowiska."),
        "scenariusz": name,
        "ustawienia": scenario,
        "krok_h": p["stanowisko"]["krok_symulacji_h"],
        "limit_kw": z["limit_przylacza_kw"],
        "nastawa_kw": c["nastawa_kw"],
        "prog_wylaczenia_kw": round(g.trip_kw(p), 1),
        "potrzeba_kwh_na_pojazd": z["potrzeba_kwh_na_autobus"],
        "skala_kw_na_amper": p["stanowisko"]["skala_kw_na_amper"],
        "tryby": {mode: dict(zip(("wynik", "kroki"), steps(mode, scenario, p))) for mode in DEMO_MODES},
    }


def all_demos(p: dict | None = None) -> dict:
    """Wszystkie przebiegi demo: nazwa scenariusza → zawartość pliku."""
    p = p or g.load_params()
    return {name: demo(name, p) for name in g.scenarios(p, "scenariusze_demo")}


def profile_file(p: dict | None = None) -> dict:
    """Plik profilu dla laptopa na stanowisku: pobór budynku na każdą godzinę zegara, bez marginesu."""
    p = p or g.load_params()
    c = p["sterownik"]
    return {
        "_opis": ("PLIK GENEROWANY, nie edytuj ręcznie. Odtwórz: python sim/demo.py. Profil budynku do trybu "
                  "bezpiecznego na stanowisku. kw[h]: najwyższy pobór "
                  "budynku o godzinie h z ostatnich historia_dni dni, bez marginesu. Laptop przyjmuje w trybie "
                  "bezpiecznym kw[godzina sceny] + margines_kw (sim.safe_building_kw); godzina sceny to zegar "
                  "zajezdni, który laptop prowadzi dla nagrania (scena zaczyna się o przyjeździe autobusów). "
                  "null = brak historii, wtedy najgorszy przypadek."),
        "historia_dni": c["historia_dni"],
        "margines_kw": c["margines_bezpieczny_kw"],
        "najgorszy_przypadek_kw": g.worst_building_kw(p),
        "kw": g.hourly_profile(p),
    }


def dump(data: dict) -> str:
    """Tekst pliku generowanego (jeden krok symulacji = jedna linia)."""
    return g.to_json(data) + "\n"


def main() -> None:
    PROFILE_PATH.write_text(dump(profile_file()), encoding="utf-8")
    print(f"{PROFILE_PATH.relative_to(g.PARAMS_PATH.parent.parent)}: profil 24 h")
    DEMO_DIR.mkdir(exist_ok=True)
    for name, data in all_demos().items():
        path = DEMO_DIR / f"{name}.json"
        path.write_text(dump(data), encoding="utf-8")
        ctl = data["tryby"]["ctl"]["wynik"]
        print(f"{path.relative_to(g.PARAMS_PATH.parent.parent)}: {len(data['tryby']['ctl']['kroki'])} kroków, "
              f"sterownik {ctl['ready']}/{len(ctl['energy_kwh'])} gotowe, {ctl['dostarczono_proc']}% energii")


if __name__ == "__main__":
    main()
