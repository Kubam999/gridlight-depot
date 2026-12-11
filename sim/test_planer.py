"""Testy planera (sim/planer.py) i przebiegów demo (sim/demo.py). Uruchom w katalogu sim/: pytest -q

Planer nie ma własnej logiki: na wejściu zajezdni referencyjnej musi dać te same liczby co rdzeń,
a przypadki z params.json muszą zgadzać się z data/expected_results.json.
"""
import copy
import json
import sys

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
    assert json.loads(json.dumps(planer.cases(P))) == EXPECTED["przypadki"], \
        "po celowej zmianie odtwórz: python sim/gridlight_sim.py --json > data/expected_results.json"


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
    # rano: robocza doba z warsztatem, potrzeba 127,8 kWh, ta sama co w tabelach rdzenia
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


def test_planner_always_gives_percent_next_to_ready_count():
    # Każde „gotowe X/N” i „mieści się X” w wyniku planera ma obok procent dostarczonej energii.
    for name, case in g.scenarios(P, "przypadki").items():
        out = planer.plan(case, P)
        counted = [(key, val) for key, val in _walk(out) if "gotowe" in val or "miesci_sie_autobusow" in val]
        assert len(counted) == 9, name      # rano, tylko_noc, 2 × zima, 2 × bez sterownika, 3 × ścieżki
        for key, val in counted:
            assert isinstance(val.get("dostarczono_proc"), int) and 0 <= val["dostarczono_proc"] <= 100, (name, key)
        # procent z bilansu doby (ścieżki) i z symulacji doby (rano) to ta sama liczba
        assert out["sciezki"]["srednio"]["dostarczono_proc"] == out["rano"]["dostarczono_proc"], name
        for season in ("zima_typowa", "zima_mroz"):
            assert out["sciezki"][season]["dostarczono_proc"] == out["zima"][season]["rano"]["dostarczono_proc"], name
    # ostrzeżenia i powód w ścieżkach są po angielsku, tak jak komunikaty błędów
    far = planer.plan({**MINIMAL, "przebieg_km": 400}, P, with_schedule=False)
    assert far["sciezki"]["srednio"]["powod"] == "charger power too low"


def _walk(node, key=""):
    """Wszystkie słowniki w zagnieżdżonym wyniku planera, z nazwą klucza."""
    if isinstance(node, dict):
        yield key, node
        for k, v in node.items():
            yield from _walk(v, k)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v, key)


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
    # zegar harmonogramu i czas okna rdzenia to wzajemne odwrotności
    dt = P["stanowisko"]["krok_symulacji_h"]
    for k in range(round(Z["okno_noc_i_poludnie_h"] / dt)):
        assert g.window_time(planer.window_clock(k * dt, P), P) == k * dt


def test_fuse_default_and_trip():
    # 25 kW: 36,1 A → zabezpieczenie 40 A; 60 kW: 86,6 A → 100 A
    assert planer.normalize({**MINIMAL, "moc_przylacza_kw": 25}, P)["zabezpieczenie_a"] == 40
    assert planer.normalize({**MINIMAL, "moc_przylacza_kw": 60}, P)["zabezpieczenie_a"] == 100
    assert planer.normalize({**MINIMAL, "zabezpieczenie_a": 80}, P)["zabezpieczenie_a"] == 80


@pytest.mark.parametrize("change, message", [
    ({"pojazdy": None}, "missing fields: pojazdy"),
    ({"kolor": "red"}, "unknown fields: kolor"),
    ({"pojazdy": 0}, "pojazdy: must be a whole number"),
    ({"przerwa_od_h": 11}, "przerwa_od_h, przerwa_do_h: give both or neither"),
    ({"przerwa_od_h": 5, "przerwa_do_h": 8}, "wyjazd_h < przerwa_od_h"),
    ({"przyjazd_h": 25}, "przyjazd_h: must be an hour"),
    ({"przyjazd_h": 5}, "wyjazd_h < przyjazd_h"),
    ({"moc_przylacza_kw": 300}, "zabezpieczenie_a: required"),
    # typy: napis, wartość logiczna, nieskończoność i NaN to nie liczby
    ({"pojazdy": "3"}, "pojazdy: must be a number"),
    ({"pojazdy": True}, "pojazdy: must be a number"),
    ({"pojazdy": 2.5}, "pojazdy: must be a whole number"),
    ({"przebieg_km": "sto"}, "przebieg_km: must be a number"),
    ({"przebieg_km": float("nan")}, "przebieg_km: must be a number"),
    ({"przebieg_km": float("inf")}, "przebieg_km: must be a number"),
    # zakresy: dawniej dzielenie przez zero albo wynik bez sensu (ujemny przebieg dawał 3/3)
    ({"przebieg_km": 0}, "przebieg_km: must be greater than 0"),
    ({"przebieg_km": -10}, "przebieg_km: must be greater than 0"),
    ({"zuzycie_kwh_km": 0}, "zuzycie_kwh_km: must be greater than 0"),
    ({"zuzycie_zima_kwh_km": -1}, "zuzycie_zima_kwh_km: must be greater than 0"),
    ({"moc_przylacza_kw": 0}, "moc_przylacza_kw: must be greater than 0"),
    ({"moc_przylacza_kw": 2}, "moc_przylacza_kw: must be greater than the controller headroom"),
    ({"budynek_kw": -5}, "budynek_kw: must be 0 or more"),
    ({"warsztat_kw": -15}, "warsztat_kw: must be 0 or more"),
    ({"warsztat_h": -2}, "warsztat_h: must be from 0 to 24"),
    ({"warsztat_h": 30}, "warsztat_h: must be from 0 to 24"),
    ({"moc_ladowarki_kw": 0}, "moc_ladowarki_kw: must be greater than 0"),
    ({"moc_ladowarki_kw": -30}, "moc_ladowarki_kw: must be greater than 0"),
    ({"napiecie_v": 0}, "napiecie_v: must be greater than 0"),
    ({"zabezpieczenie_a": 0}, "zabezpieczenie_a: must be greater than 0"),
    ({"zabezpieczenie_a": 10}, "zabezpieczenie_a: lower than the current at the connection power"),
    ({"sprawnosc_ladowania": 0}, "sprawnosc_ladowania: must be a fraction"),
    ({"sprawnosc_ladowania": 90}, "sprawnosc_ladowania: must be a fraction"),
    ({"glebokosc_rozladowania": 80}, "glebokosc_rozladowania: must be a fraction"),
    ({"dni_robocze": 2.5}, "dni_robocze: must be a whole number"),
    ({"dni_robocze": 8}, "dni_robocze: must be from 1 to 7"),
    ({"bateria_nominalna_kwh": []}, "bateria_nominalna_kwh: must be a number"),
    ({"bateria_nominalna_kwh": [350, 260]}, "bateria_nominalna_kwh: must be a number"),
    ({"bateria_nominalna_kwh": -5}, "bateria_nominalna_kwh: must be a number"),
    ({"bateria_nominalna_kwh": "duza"}, "bateria_nominalna_kwh: must be a number"),
    # godziny muszą leżeć na siatce symulacji, inaczej okno byłoby po cichu zaokrąglane
    ({"przyjazd_h": 19.1}, "przyjazd_h: must be on the 15-minute grid"),
    ({"przerwa_od_h": 11.2, "przerwa_do_h": 14}, "przerwa_od_h: must be on the 15-minute grid"),
])
def test_invalid_input(change, message):
    with pytest.raises(ValueError, match=message) as error:
        planer.plan({**MINIMAL, **change}, P)
    assert str(error.value).isascii()       # komunikaty po angielsku, jak ostrzeżenia, bo trafiają do interfejsu


@pytest.mark.parametrize("bad", [None, [], "x", 5])
def test_input_must_be_a_dict(bad):
    with pytest.raises(ValueError, match="input: must be an object"):
        planer.plan(bad, P)


def test_valid_edge_inputs_still_work():
    # pół godziny i kwadrans są na siatce; jedna bateria jako liczba; warsztat 0 h = brak warsztatu
    out = planer.plan({**MINIMAL, "przyjazd_h": 19.5, "wyjazd_h": 5.75, "bateria_nominalna_kwh": 300,
                       "warsztat_kw": 15, "warsztat_h": 0}, P)
    assert out["okno_h"]["noc"] == 10.25 and out["zima"]["uzyteczna_bateria_kwh"] == [240.0, 240.0]
    assert out["ustawienia_sterownika"]["oczekiwane_godziny_warsztatu"] == []
    assert out["rano"]["szczyt_kw"] == C["nastawa_kw"]
    assert "NaN" not in json.dumps(out) and "Infinity" not in json.dumps(out)


@pytest.mark.parametrize("start, length, rows_with_workshop, hours_in_stay", [
    (19, 2, ("19:00", "20:45", 8), 2),       # jak zajezdnia referencyjna
    (12, 2, ("12:00", "13:45", 8), 2),       # w przerwie w południe
    (18, 2, ("19:00", "19:45", 4), 1),       # zaczyna godzinę przed przyjazdem
    (5, 2, ("05:00", "05:45", 4), 1),        # kończy godzinę po wyjeździe
    (23, 2, ("23:00", "00:45", 8), 2),       # przez północ
    (8, 8, ("11:00", "13:45", 12), 3),       # warsztat dzienny: wspólna tylko przerwa w południe
    (15, 2, None, 0),                        # w czasie kursów
])
def test_workshop_at_any_clock_hour(start, length, rows_with_workshop, hours_in_stay):
    # Harmonogram, zapas doby i bilans tygodnia muszą widzieć warsztat w tych samych godzinach zegara.
    out = planer.plan({**SCHOOL, "warsztat_od_h": start, "warsztat_h": length}, P)
    busy = [row["godzina"] for row in out["harmonogram"] if row["budynek_kw"] > SCHOOL["budynek_kw"]]
    assert ((busy[0], busy[-1], len(busy)) if busy else None) == rows_with_workshop
    free_kwh = (C["nastawa_kw"] - Z["budynek_bazowy_kw"]) * Z["okno_noc_i_poludnie_h"]
    margin = free_kwh - Z["skok_warsztatu_kw"] * hours_in_stay - Z["autobusy"] * g.need_kwh(P)
    assert out["zapas"]["kwh_na_dobe"] == round(margin, 1)
    assert out["rano"]["gotowe"] == 3 and max(row["pobor_kw"] for row in out["harmonogram"]) <= C["nastawa_kw"] + 1e-6
    end = (start + length) % 24
    assert out["ustawienia_sterownika"]["oczekiwane_godziny_warsztatu"] == [[f"{start:02d}:00", f"{end:02d}:00"]]
    # tydzień liczy na zegarze: warsztat w czasie kursów daje baterię jak bez warsztatu
    if hours_in_stay == 0:
        no_workshop = g.with_changes(P, {"tydzien.warsztat_od_h": None})
        assert out["zima"]["zima_mroz"]["bateria_tygodniowa_kwh"] == g.week_table(no_workshop)["zima_mroz"]["przerwa_codziennie"]
    # tylko_noc nie widzi warsztatu z przerwy w południe
    night_rows = sum(1 for clock in busy if not SCHOOL["przerwa_od_h"] <= int(clock[:2]) < SCHOOL["przerwa_do_h"])
    night = planer.plan({**SCHOOL, "warsztat_od_h": start, "warsztat_h": length, "przerwa_od_h": None,
                         "przerwa_do_h": None}, P)
    assert out["tylko_noc"] == night["rano"]
    assert sum(1 for row in night["harmonogram"] if row["budynek_kw"] > SCHOOL["budynek_kw"]) == night_rows


def test_no_midday_break_needs_no_week_variant():
    # bez przerwy w wejściu tydzień nie ma przerwy, więc każdy wariant tygodnia daje tę samą baterię
    trucks = planer.to_params(planer.normalize(P["przypadki"]["przewoznik_ciezarowek"], P), P)
    assert len({g.required_battery_kwh(trucks, "zima_mroz", **flags) for flags in g.WEEK_VARIANTS.values()}) == 1


def test_command_line_reports_errors_in_one_line(monkeypatch, tmp_path, capsys):
    bad = tmp_path / "zle.json"
    bad.write_text(json.dumps({**MINIMAL, "pojazdy": 0}), encoding="utf-8")
    for args, text in ((["--przypadek", "nie_ma"], "autobusy_szkolne"), ([str(bad)], "pojazdy"),
                       ([str(tmp_path / "brak.json")], "Error"), (["--przypadek"], "give a case name")):
        monkeypatch.setattr(sys, "argv", ["planer.py", *args])
        with pytest.raises(SystemExit) as stop:
            planer.main()
        assert str(stop.value).startswith("Error: ") and text in str(stop.value)
    monkeypatch.setattr(sys, "argv", ["planer.py", "--przypadek", "autobusy_szkolne"])
    planer.main()
    assert json.loads(capsys.readouterr().out)["rano"]["gotowe"] == 3


def test_costs_quantities_and_rates():
    out = planer.plan(SCHOOL, P, with_schedule=False)
    k = out["koszty"]["zima_mroz"]
    assert k["przylacze_ze_sterownikiem"]["przyrost_kw"] == 10                          # 50 − 40 kW
    assert k["bufor_ze_sterownikiem"]["bufor_nominalny_kwh"] == round(134.7 / 0.9, 1)
    assert k["przylacze_bez_sterownika"]["przylacze_kw"] == 110 and k["przylacze_bez_sterownika"]["przyrost_kw"] == 70
    assert k["sterowanie"]["domyka_dobe"] is False and out["koszty"]["srednio"]["sterowanie"]["domyka_dobe"]
    # bez stawek kwoty są null, a ilości zostają
    empty = g.with_changes(P, {"koszty.przylacze_zl_za_kw": None, "koszty.bufor_zl_za_kwh": None,
                               "koszty.oplata_stala.powyzej_progu_zl_za_kw_mies": None})
    ke = planer.plan(SCHOOL, empty, with_schedule=False)["koszty"]["zima_mroz"]
    assert ke["przylacze_bez_sterownika"]["naklady_zl"] is None
    assert ke["przylacze_bez_sterownika"]["oplaty_stale_zl"] is None
    assert ke["bufor_ze_sterownikiem"]["naklady_zl"] is None
    assert ke["przylacze_bez_sterownika"]["przyrost_kw"] == 70
    # ze stawkami (liczby testowe, nie dane): dotacja obniża nakłady, a nie opłaty stałe
    years = P["koszty"]["lata_porownania"]
    rates = copy.deepcopy(P)
    rates["koszty"].update({"wdrozenie_sterownika": {"a": 1000, "b": 2000}, "przylacze_zl_za_kw": 100,
                            "oplata_stala": {"prog_kw": 40, "do_progu_zl_za_kw_mies": 10,
                                             "powyzej_progu_zl_za_kw_mies": 10},
                            "bufor_zl_za_kwh": 50, "ladowarka_szt": 7})
    kr = planer.plan(SCHOOL, rates, with_schedule=False)["koszty"]
    assert kr["wdrozenie_sterownika_zl"] == 3000 and kr["ladowarki_zl"] == 21
    row = kr["zima_mroz"]["przylacze_ze_sterownikiem"]
    assert row["naklady_zl"] == 3000 + 10 * 100
    assert row["oplaty_stale_zl"] == 10 * 10 * 12 * years                                # ta sama stawka: sam przyrost
    assert row["razem_po_dotacji_zl"] == {"0%": 4000 + 12000, "50%": 2000 + 12000, "85%": 600 + 12000}
    buf = kr["zima_mroz"]["bufor_ze_sterownikiem"]
    assert buf["naklady_zl"] == 3000 + round(50 * buf["bufor_nominalny_kwh"])
    assert kr["srednio"]["przylacze_ze_sterownikiem"]["przyrost_kw"] == 0
    assert kr["srednio"]["przylacze_ze_sterownikiem"]["zmiana_grupy_taryfowej"] is False
    # próg grupy taryfowej: powyżej progu wyższa stawka dotyczy całej mocy umownej, nie tylko przyrostu
    rates["koszty"]["oplata_stala"] = {"prog_kw": 40, "do_progu_zl_za_kw_mies": 5, "powyzej_progu_zl_za_kw_mies": 10}
    row = planer.plan(SCHOOL, rates, with_schedule=False)["koszty"]["zima_mroz"]["przylacze_ze_sterownikiem"]
    assert row["oplaty_stale_zl"] == (50 * 10 - 40 * 5) * 12 * years and row["zmiana_grupy_taryfowej"] is True
    # zajezdnia już powyżej progu: zostaje w tej samej grupie i płaci tylko za przyrost
    big = planer.plan({**SCHOOL, "moc_przylacza_kw": 45}, rates, with_schedule=False)["koszty"]["zima_mroz"]
    row = big["przylacze_bez_sterownika"]
    assert row["oplaty_stale_zl"] == row["przyrost_kw"] * 10 * 12 * years and row["zmiana_grupy_taryfowej"] is False


def test_real_rates_and_cases_without_amounts():
    k = P["koszty"]
    kit = sum(k["wdrozenie_sterownika"].values())
    out = planer.cases(P)
    school = out["autobusy_szkolne"]["koszty"]
    assert school["wdrozenie_sterownika_zl"] == kit and school["srednio"]["sterowanie"]["naklady_zl"] == kit
    row = school["zima_mroz"]["przylacze_ze_sterownikiem"]                               # 40 → 50 kW
    assert row["naklady_zl"] == kit + round(10 * k["przylacze_zl_za_kw"])
    fixed = k["oplata_stala"]
    assert row["oplaty_stale_zl"] == round((50 * fixed["powyzej_progu_zl_za_kw_mies"]
                                            - 40 * fixed["do_progu_zl_za_kw_mies"]) * 12 * k["lata_porownania"])
    # każda stawka ma źródło, a szacunki są na liście do potwierdzenia
    assert set(k["wdrozenie_sterownika"]) | {"przylacze_zl_za_kw", "oplata_stala", "bufor_zl_za_kwh"} <= set(k["zrodla"])
    assert {"wdrozenie_sterownika.montaz_i_uruchomienie", "bufor_zl_za_kwh"} <= set(k["do_potwierdzenia"])
    # przypadek spoza Polski: polska taryfa się nie stosuje, więc same ilości
    abroad = out["slaba_siec_poza_europa"]["koszty"]
    assert k["przypadki_bez_kwot"] == ["slaba_siec_poza_europa"] and abroad["wdrozenie_sterownika_zl"] is None
    row = abroad["srednio"]["przylacze_bez_sterownika"]
    assert row["naklady_zl"] is None and row["oplaty_stale_zl"] is None and row["zmiana_grupy_taryfowej"] is None
    assert row["przyrost_kw"] > 0


def test_placeholder_cases_are_marked():
    for name, case in g.scenarios(P, "przypadki").items():
        assert case["opis"], name
        assert set(case["do_potwierdzenia"]) <= set(case), name
        if name != "autobusy_szkolne":
            # każdy przypadek bez danych od firm ma do potwierdzenia co najmniej flotę, przebieg i przyłącze
            assert {"pojazdy", "przebieg_km", "moc_przylacza_kw"} <= set(case["do_potwierdzenia"]), name


# ---------------------------------------------------------------- plik dla strony projektu

def test_reference_plan_file_matches_planner():
    assert planer.REFERENCE_PLAN_PATH.read_text(encoding="utf-8") == g.to_json(planer.reference_plan(P)) + "\n", \
        "po celowej zmianie odtwórz: python sim/planer.py --json > data/plan_referencyjny.json"


def test_reference_plan_content():
    r = planer.reference_plan(P)
    assert r["przypadek"] == "autobusy_szkolne" and r["plan"] == planer.plan(SCHOOL, P, with_schedule=False)
    assert "harmonogram" not in r["plan"]
    # warianty: oba końce zakresu z ankiet, reszta wejścia jak w zajezdni referencyjnej
    survey_km = P["ankiety"]["przebieg_autobusu_szkolnego_km"]
    assert [v["przebieg_km"] for v in r["przebieg_z_ankiet"]] == survey_km
    assert min(survey_km) > Z["przebieg_km"]        # strona pisze, że ankiety to więcej niż nasze założenie
    for v in r["przebieg_z_ankiet"]:
        assert v["plan"]["wejscie"] == {**r["plan"]["wejscie"], "przebieg_km": v["przebieg_km"]}
        assert v["plan"] == planer.plan({**SCHOOL, "przebieg_km": v["przebieg_km"]}, P, with_schedule=False)
    # dłuższy przebieg na tym samym przyłączu: nie więcej pojazdów domyka dobę i nie więcej energii
    days = [r["plan"]] + [v["plan"] for v in r["przebieg_z_ankiet"]]
    for shorter, longer in zip(days, days[1:]):
        assert shorter["sciezki"]["srednio"]["miesci_sie_autobusow"] >= longer["sciezki"]["srednio"]["miesci_sie_autobusow"]
        assert shorter["rano"]["dostarczono_proc"] >= longer["rano"]["dostarczono_proc"]
    assert days[0]["rano"]["gotowe"] == Z["autobusy"] and days[1]["rano"]["gotowe"] < Z["autobusy"]


def test_command_line_json_prints_the_reference_plan(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["planer.py", "--json"])
    planer.main()
    assert capsys.readouterr().out == planer.REFERENCE_PLAN_PATH.read_text(encoding="utf-8")


def test_survey_numbers_are_ranges():
    # dane zbiorcze z ankiet: tylko pary, zakres [od, do] albo udział [ile, z ilu], bez nazw firm i gmin
    for key, value in g.scenarios(P, "ankiety").items():
        assert len(value) == 2 and 0 < value[0] <= value[1], key


def test_survey_distance_band_is_the_reference_distance():
    # ankieta pytała o przedział „do 100 km”, a strona pisze ten próg jako zajezdnia.przebieg_km
    assert Z["przebieg_km"] == 100
    a = P["ankiety"]
    assert a["gminy_do_100_km"][0] > a["gminy_do_100_km"][1] / 2    # strona: „most school buses”


# ---------------------------------------------------------------- demo

def test_demo_files_match_core():
    for name, data in demo.all_demos(P).items():
        path = demo.DEMO_DIR / f"{name}.json"
        assert path.read_text(encoding="utf-8") == demo.dump(data), f"{path}: uruchom python sim/demo.py"


def test_demo_marks_a_trip():
    # żaden scenariusz demo nie wyłącza przyłącza, więc stan tripped sprawdzamy na ładowarkach bez sterowania
    result, steps = demo.steps(g.UNCONTROLLED, P["scenariusze_progowe"]["bez_sterowania"], P)
    assert result["trip"] and len(steps) == 1
    assert steps[-1]["stan"] == "tripped" and steps[-1]["alarm"] and steps[-1]["wylaczenie"]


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
