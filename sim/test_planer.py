"""Testy planera (sim/planer.py) i przebiegów demo (sim/demo.py). Uruchom w katalogu sim/: pytest -q

Planer nie ma własnej logiki: na wejściu zajezdni referencyjnej musi dać te same liczby co rdzeń,
a przypadki z params.json muszą zgadzać się z data/expected_results.json.
"""
import copy
import json

import pytest

import demo
import gridlight_sim as g
import planer

P = g.load_params()
Z, C, W = P["zajezdnia"], P["sterownik"], P["tydzien"]
EXPECTED = json.loads((g.PARAMS_PATH.parent / "expected_results.json").read_text(encoding="utf-8"))
SCHOOL = P["przypadki"]["autobusy_szkolne"]
MINIMAL = {"pojazdy": 3, "przebieg_km": 100, "zuzycie_kwh_km": 1.15, "moc_przylacza_kw": 40,
           "budynek_kw": 5, "przyjazd_h": 19, "wyjazd_h": 6}


def test_cases_match_expected():
    assert json.loads(json.dumps(planer.cases(P))) == EXPECTED["przypadki"]


def test_school_case_is_the_reference_depot():
    # przypadek autobusów szkolnych to te same liczby co sekcje zajezdnia i tydzien
    x = planer.normalize(SCHOOL, P)
    q = planer.to_params(x, P)
    for key in ("autobusy", "przebieg_km", "zuzycie_kwh_km", "zuzycie_zima_kwh_km", "zuzycie_zima_typowe_kwh_km",
                "limit_przylacza_kw", "budynek_bazowy_kw", "skok_warsztatu_kw", "skok_warsztatu_h",
                "maks_na_wyjscie_kw", "bateria_nominalna_kwh", "okno_noc_h", "okno_noc_i_poludnie_h",
                "zabezpieczenie_przedlicznikowe_a", "glebokosc_rozladowania", "sprawnosc_ladowania"):
        assert q["zajezdnia"][key] == Z[key], key
    for key in ("wyjazd_h", "przerwa_od_h", "przerwa_do_h", "przyjazd_h", "dni_robocze", "warsztat_od_h"):
        assert q["tydzien"][key] == W[key], key
    assert q["sterownik"]["nastawa_kw"] == C["nastawa_kw"]
    assert q["sterownik"]["historia_warsztatu_h"] == C["historia_warsztatu_h"]


def test_school_case_uses_core_numbers():
    out = planer.plan(SCHOOL, P)
    assert out["sciezki"] == {s: g.three_paths(P, s) for s in g.SEASONS}
    week = g.week_table(P)
    for season in ("zima_typowa", "zima_mroz"):
        assert out["zima"][season]["bateria_tygodniowa_kwh"] == week[season]["przerwa_codziennie"]
        assert out["zima"][season]["wystarcza_bateria"] == week["wystarcza_bateria"][season]["przerwa_codziennie"]
    # rano: robocza doba z warsztatem, potrzeba 127,8 kWh (rdzeń zaokrągla w tabelach do 128)
    assert out["rano"]["gotowe"] == 3 and out["rano"]["dostarczono_proc"] == 100
    ref = g.simulate("ctl", P["scenariusze"]["skok_w_warsztacie"], P)
    assert out["rano"]["szczyt_kw"] == ref.peak_kw and out["rano"]["gotowe"] == ref.ready
    assert out["zapas"]["kwh_na_dobe"] == 48.7
    # bez sterownika: bezpieczny stały podział 0/3, ładowarki pełną mocą wyłączają przyłącze
    assert out["bez_sterownika"]["staly_podzial_bezpieczny"]["gotowe"] == 0
    full = out["bez_sterownika"]["ladowarki_pelna_moc"]
    assert full["wylaczenie"] and full["szczyt_kw"] == 110.0
    assert out["przylacze"]["przylacze_bez_sterownika_kw"] == 110
    assert out["przylacze"]["zabezpieczenie_a"] == Z["zabezpieczenie_przedlicznikowe_a"]


def test_controller_settings():
    s = planer.plan(SCHOOL, P, with_schedule=False)["ustawienia_sterownika"]
    # (38 − 5 − 15) / 3 = 6 kW na ładowarkę, tyle samo co SAFE_DUTY na stanowisku (bench_values)
    assert s["nastawa_kw"] == 38 and s["moc_awaryjna_na_ladowarke_kw"] == 6.0
    assert s["moc_awaryjna_na_ladowarke_kw"] == g.bench_values(P)["bez_laptopa_kw_na_wyjscie"]
    assert s["moc_awaryjna_a_na_faze"] == 8.7
    assert s["oczekiwane_godziny_warsztatu"] == [["19:00", "21:00"]]
    profile = s["ocpp_tx_default_profile"]["csChargingProfiles"]
    assert profile["chargingProfilePurpose"] == "TxDefaultProfile"
    assert profile["chargingSchedule"]["chargingSchedulePeriod"] == [{"startPeriod": 0, "limit": 6000}]
    # awaryjny podział nigdy nie przekracza nastawy przy najgorszym poborze budynku
    for case in g.scenarios(P, "przypadki").values():
        out = planer.plan(case, P, with_schedule=False)
        x, st = out["wejscie"], out["ustawienia_sterownika"]
        worst = x["budynek_kw"] + x["warsztat_kw"]
        assert worst + x["pojazdy"] * st["moc_awaryjna_na_ladowarke_kw"] <= st["nastawa_kw"] + 1e-9
    # budynek, który sam zjada nastawę: moc awaryjna 0 i ostrzeżenie
    heavy = planer.plan({**MINIMAL, "budynek_kw": 30, "warsztat_kw": 15}, P, with_schedule=False)
    assert heavy["ustawienia_sterownika"]["moc_awaryjna_na_ladowarke_kw"] == 0
    assert heavy["ustawienia_sterownika"]["ostrzezenia"]


def test_minimal_input_and_defaults():
    out = planer.plan(MINIMAL, P)
    x = out["wejscie"]
    assert x["moc_ladowarki_kw"] == Z["maks_na_wyjscie_kw"] == 30
    assert x["zuzycie_zima_kwh_km"] == x["zuzycie_kwh_km"]            # bez zimy, gdy nie podano
    assert x["warsztat_kw"] == 0 and x["przerwa_od_h"] is None
    assert out["okno_h"] == {"noc": 11, "noc_i_poludnie": 11}
    # bez przerwy w południe i bez warsztatu doba to sama noc (tylko_noc bez warsztatu z tabeli: 95%)
    assert out["rano"] == out["tylko_noc"]
    assert out["rano"]["dostarczono_proc"] == 95 and out["rano"]["gotowe"] == 0
    assert len(out["harmonogram"]) == 11 / P["stanowisko"]["krok_symulacji_h"]
    assert out["harmonogram"][0]["godzina"] == "19:00" and out["harmonogram"][-1]["godzina"] == "05:45"
    assert out["ustawienia_sterownika"]["oczekiwane_godziny_warsztatu"] == []


def test_schedule_clock_follows_night_then_midday():
    h = planer.plan(SCHOOL, P)["harmonogram"]
    clocks = [row["godzina"] for row in h]
    assert clocks[0] == "19:00" and clocks[43] == "05:45" and clocks[44] == "11:00" and clocks[-1] == "13:45"
    for row in h:
        assert row["pobor_kw"] <= C["nastawa_kw"] + 1e-6
        assert all(0 <= p <= Z["maks_na_wyjscie_kw"] + 1e-9 for p in row["moc_kw"])


def test_fuse_default_and_trip():
    # 25 kW: 36,1 A → zabezpieczenie 40 A; 60 kW: 86,6 A → 100 A
    assert planer.normalize({**MINIMAL, "moc_przylacza_kw": 25}, P)["zabezpieczenie_a"] == 40
    assert planer.normalize({**MINIMAL, "moc_przylacza_kw": 60}, P)["zabezpieczenie_a"] == 100
    assert planer.normalize({**MINIMAL, "zabezpieczenie_a": 80}, P)["zabezpieczenie_a"] == 80


@pytest.mark.parametrize("change, message", [
    ({"pojazdy": None}, "brak pól"),
    ({"kolor": "red"}, "nieznane pola"),
    ({"pojazdy": 0}, "pojazdy"),
    ({"przerwa_od_h": 11}, "obie albo żadna"),
    ({"przerwa_od_h": 5, "przerwa_do_h": 8}, "wyjazd_h < przerwa_od_h"),
    ({"przyjazd_h": 25}, "godzina"),
    ({"przyjazd_h": 5}, "wyjazd_h < przyjazd_h"),
])
def test_invalid_input(change, message):
    with pytest.raises(ValueError, match=message):
        planer.normalize({**MINIMAL, **change}, P)


def test_costs_quantities_and_rates():
    out = planer.plan(SCHOOL, P, with_schedule=False)
    k = out["koszty"]["zima_mroz"]
    assert k["przylacze_ze_sterownikiem"]["przyrost_kw"] == 10                          # 50 − 40 kW
    assert k["bufor_ze_sterownikiem"]["bufor_nominalny_kwh"] == round(134.7 / 0.9, 1)
    assert k["przylacze_bez_sterownika"]["przylacze_kw"] == 110 and k["przylacze_bez_sterownika"]["przyrost_kw"] == 70
    assert k["sterowanie"]["domyka_dobe"] is False and out["koszty"]["srednio"]["sterowanie"]["domyka_dobe"]
    # bez stawek kwoty są null
    assert P["koszty"]["przylacze_zl_za_kw"] is None and k["przylacze_bez_sterownika"]["naklady_zl"] is None
    # ze stawkami (liczby testowe, nie dane): dotacja obniża nakłady, a nie opłaty stałe
    rates = copy.deepcopy(P)
    rates["koszty"].update({"wdrozenie_sterownika": {"a": 1000, "b": 2000}, "przylacze_zl_za_kw": 100,
                            "oplata_stala_zl_za_kw_mies": 10, "bufor_zl_za_kwh": 50, "ladowarka_szt": 7})
    kr = planer.plan(SCHOOL, rates, with_schedule=False)["koszty"]
    assert kr["wdrozenie_sterownika_zl"] == 3000 and kr["ladowarki_zl"] == 21
    row = kr["zima_mroz"]["przylacze_ze_sterownikiem"]
    assert row["naklady_zl"] == 3000 + 10 * 100
    assert row["oplaty_stale_zl"] == 10 * 10 * 12 * P["koszty"]["lata_porownania"]
    assert row["razem_po_dotacji_zl"] == {"0%": 4000 + 12000, "50%": 2000 + 12000, "85%": 600 + 12000}
    buf = kr["zima_mroz"]["bufor_ze_sterownikiem"]
    assert buf["naklady_zl"] == 3000 + round(50 * buf["bufor_nominalny_kwh"])
    assert kr["srednio"]["przylacze_ze_sterownikiem"]["przyrost_kw"] == 0


def test_placeholder_cases_are_marked():
    for name, case in g.scenarios(P, "przypadki").items():
        assert case["opis"], name
        assert set(case["do_potwierdzenia"]) <= set(case), name
        if name != "autobusy_szkolne":
            # każdy przypadek bez danych od firm ma do potwierdzenia co najmniej flotę, przebieg i przyłącze
            assert {"pojazdy", "przebieg_km", "moc_przylacza_kw"} <= set(case["do_potwierdzenia"]), name


# ---------------------------------------------------------------- demo

def test_demo_files_match_core():
    for name, data in demo.all_demos(P).items():
        path = demo.DEMO_DIR / f"{name}.json"
        assert path.read_text(encoding="utf-8") == demo.dump(data), f"{path}: uruchom python sim/demo.py"


def test_demo_scenarios():
    d = demo.all_demos(P)
    night, ws, fail = (d[k]["tryby"] for k in ("zwykla_noc", "warsztat", "awaria_czujnika"))
    assert night["ctl"]["wynik"] == g.simulate("ctl", P["scenariusze"]["zwykly_dzien"], P).__dict__
    assert ws["s10"]["wynik"] == g.simulate("s10", P["scenariusze"]["skok_w_warsztacie"], P).__dict__
    # warsztat: s10 przekracza moc umowną z alarmem, sterownik trzyma nastawę
    assert any(s["przekroczenie"] and s["alarm"] for s in ws["s10"]["kroki"])
    assert max(s["pobor_kw"] for s in ws["ctl"]["kroki"]) <= C["nastawa_kw"] + 1e-6
    # awaria czujnika o 22:00: wcześniej normal, potem safe z alarmem i budynkiem z profilu
    steps = fail["ctl"]["kroki"]
    first_safe = next(s for s in steps if s["stan"] == "safe")
    assert first_safe["godzina"] == "22:00"
    assert all(s["stan"] == "normal" and not s["alarm"] for s in steps if s["t_h"] < 3)
    assert all(s["stan"] == "safe" and s["alarm"] for s in steps if s["t_h"] >= 3)
    assert first_safe["budynek_przyjety_kw"] == Z["budynek_bazowy_kw"] + C["margines_bezpieczny_kw"]
    assert fail["ctl"]["wynik"]["ready"] == Z["autobusy"]
    for data in d.values():
        for mode in data["tryby"].values():
            for s in mode["kroki"]:
                assert abs(s["pobor_a"] * data["skala_kw_na_amper"] - s["pobor_kw"]) < 1e-2


def test_sensor_failure_later_equals_core_rules():
    # awaria od początku okna (awaria_od_h = 0) daje to samo co dotychczasowe scenariusze awarii
    sc = P["scenariusze"]["awaria_czujnika"]
    assert g.simulate("ctl", {**sc, "awaria_od_h": 0}, P) == g.simulate("ctl", sc, P)
    # ostatni_pomiar po awarii o 22:00 bierze ostatni pomiar sprzed awarii
    trace = []
    g.simulate("ctl", P["scenariusze_demo"]["awaria_czujnika"], P, safe_mode="ostatni_pomiar", trace=trace)
    at = next(s for s in trace if s["stan"] == "safe")
    assert at["budynek_przyjety_kw"] == Z["budynek_bazowy_kw"] + C["margines_bezpieczny_kw"]


def test_profile_file_for_the_bench():
    # decyzja z 25.11: laptop na stanowisku wczytuje profil z pliku zamiast zbierać 7 dni historii
    assert demo.PROFILE_PATH.read_text(encoding="utf-8") == demo.dump(demo.profile_file(P)), "uruchom python sim/demo.py"
    f = demo.profile_file(P)
    assert len(f["kw"]) == 24
    assert f["kw"][19] == f["kw"][20] == Z["budynek_bazowy_kw"] + Z["skok_warsztatu_kw"]
    assert f["kw"][21] == f["kw"][3] == Z["budynek_bazowy_kw"]
    # plik + margines daje to samo co rdzeń w trybie bezpiecznym, w każdej pełnej godzinie okna
    for k in range(int(Z["okno_noc_h"])):
        clock = (W["przyjazd_h"] + k) % 24
        assert f["kw"][clock] + f["margines_kw"] == g.safe_building_kw("profil", P, k, k, 0.0)
    assert g.hourly_profile(g.with_changes(P, {"sterownik.historia_warsztatu_h": None})) is None
    assert P["stanowisko"]["miganie_diody_hz"] > 0
