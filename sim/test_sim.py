"""Testy rdzenia. Uruchom w katalogu sim/: pytest -q

1. Wyniki wzorcowe: symulacja daje liczby z data/expected_results.json.
2. Liczby z dokumentu zespołu „Ocena z 24.11: odpowiedź i decyzje” (nastawa 38 kW, tryb bezpieczny, zima).
3. Wzory liczone ręcznie, bez pętli symulacji: doba, tryb bezpieczny, tydzień, trzy ścieżki.
4. Progi: przekroczenie mocy umownej (40 kW) to nie wyłączenie; wyłącza dopiero prąd ponad 1,45 × 63 A.
5. Niezmienniki: limity mocy, nieobecny autobus nie ładuje, bilans energii, krok 5 min daje te same wyniki,
   moc niewykorzystana przez jeden pojazd wraca do pozostałych.
6. Dwie osie czasu: godziny warsztatu na zegarze a czas okna ładowania.
7. Punkt odniesienia „harmonogram na zegarze” i procent energii przy każdej liczbie gotowych pojazdów.

Dokument zespołu liczył potrzebę zaokrągloną do 128 kWh na autobus. Od 25.11 liczymy 127,8 kWh
(100 × 1,15 / 0,9), więc liczby z dokumentu mają tu wartości o 0,6 kWh mniejsze (3 × 0,2 kWh).

W tabeli trybu bezpiecznego trzeci element krotki znaczy „przekracza moc umowną”, a nie „wyłącza”:
przy 50 kW (72 A, 1,15 In) zabezpieczenie 63 A nie musi zadziałać, więc ładowanie trwa.
"""
import json
import math
import random
from pathlib import Path

import gridlight_sim as g

ROOT = Path(__file__).resolve().parent.parent
EXPECTED_ALL = json.loads((ROOT / "data" / "expected_results.json").read_text(encoding="utf-8"))
EXPECTED = EXPECTED_ALL["wyniki"]
REGENERATE = "po celowej zmianie odtwórz: python sim/gridlight_sim.py --json > data/expected_results.json"

P = g.load_params()
Z, C, W = P["zajezdnia"], P["sterownik"], P["tydzien"]
# Bilans bez warsztatu, jak w dokumencie z 24.11 i przed punktem 6 planu z 25.11
P0 = g.with_changes(P, {"tydzien.warsztat_od_h": None})
# Warsztat w roboczy wieczór zabiera każdemu autobusowi tyle energii w baterii (15 kW × 2 h / 3 × 0,9 = 9 kWh)
WORKSHOP_KWH_PER_BUS = Z["skok_warsztatu_kw"] * Z["skok_warsztatu_h"] / Z["autobusy"] * Z["sprawnosc_ladowania"]


def close(a, b, tol):
    return abs(a - b) <= tol


# ---------------------------------------------------------------- 1. wyniki wzorcowe

def test_table_matches_expected():
    assert g.table() == EXPECTED, REGENERATE


def test_other_tables_match_expected():
    exp = g.expected_results()
    assert set(exp) == set(EXPECTED_ALL), REGENERATE
    for key in ("progi", "zabezpieczenie", "tryb_bezpieczny", "tydzien", "sciezki", "stanowisko"):
        assert exp[key] == EXPECTED_ALL[key], (key, REGENERATE)


def test_generated_json_is_plain_json_with_one_result_per_line():
    exp = g.expected_results()
    text = g.to_json(exp)
    assert json.loads(text) == json.loads(json.dumps(exp))
    assert '   "s10": {"peak_kw": 35.0, "trip": false, "ready": 3,' in text      # wynik w jednej linii
    assert g.to_json({"a": [1, 2], "b": None}) == '{\n "a": [1, 2],\n "b": null\n}'
    assert g.to_json([{"a": 1}, {"a": 2}], 1) == '[\n  {"a": 1},\n  {"a": 2}\n ]'


# ---------------------------------------------------------------- 2. liczby z dokumentu zespołu

# dokument „Ocena z 24.11”, tabela trybu bezpiecznego:
# (gotowe albo None, brak kWh albo None, przekracza moc umowną); None = dokument nie podaje liczby
SAFE_24_11 = {
    ("awaria_czujnika", "s10"): (3, None, False),
    ("awaria_czujnika", "najgorszy"): (0, 131.4, False),          # w dokumencie 132 (potrzeba 128)
    ("awaria_czujnika", "ostatni_pomiar"): (0, 125.4, False),     # w dokumencie 126
    ("awaria_czujnika", "profil"): (3, None, False),
    ("awaria_i_warsztat_jak_zwykle", "s10"): (None, None, True),
    ("awaria_i_warsztat_jak_zwykle", "najgorszy"): (0, None, False),
    ("awaria_i_warsztat_jak_zwykle", "ostatni_pomiar"): (None, None, True),
    ("awaria_i_warsztat_jak_zwykle", "profil"): (3, None, False),
    ("awaria_i_warsztat_o_innej_porze", "s10"): (None, None, True),
    ("awaria_i_warsztat_o_innej_porze", "najgorszy"): (0, None, False),
    ("awaria_i_warsztat_o_innej_porze", "ostatni_pomiar"): (0, None, False),
    ("awaria_i_warsztat_o_innej_porze", "profil"): (None, None, True),
}


def test_safe_mode_table_matches_team_document():
    res = g.safe_table()
    assert len(res) * len(next(iter(res.values()))) == len(SAFE_24_11)
    for (sc, col), (ready, short, over) in SAFE_24_11.items():
        r = res[sc][col]
        assert (r["przekroczenie_h"] > 0) == over and not r["trip"], (sc, col, r)
        if ready is not None:
            assert r["ready"] == ready, (sc, col, r)
        if short is not None:
            assert r["short_kwh"] == short, (sc, col, r)


def test_setpoint_results_match_team_document():
    res = g.table()
    # „Z nastawą 38 kW symulacja daje w nocy 0/3 i brak 21 kWh”; przy potrzebie 127,8 kWh brak 20,4 kWh
    assert (res["tylko_noc"]["ctl"]["ready"], res["tylko_noc"]["ctl"]["short_kwh"]) == (0, 20.4)
    # „zwykły dzień 3/3 z zapasem 20%, skok w warsztacie 3/3, późny powrót 3/3”
    for sc in ("zwykly_dzien", "skok_w_warsztacie", "pozny_powrot"):
        assert res[sc]["ctl"]["ready"] == Z["autobusy"], sc
    available = (C["nastawa_kw"] - Z["budynek_bazowy_kw"]) * Z["okno_noc_i_poludnie_h"]
    assert close(available / (Z["autobusy"] * Z["potrzeba_kwh_na_autobus"]) - 1, 0.205, 0.001)
    # przy „tylko noc 0/3” autobusy dostają 95% energii: 1 − 20,4 / 383,4
    assert res["tylko_noc"]["ctl"]["dostarczono_proc"] == 95
    for cols in res.values():
        for r in cols.values():
            total = Z["autobusy"] * Z["potrzeba_kwh_na_autobus"]
            assert r["dostarczono_proc"] == round(100 * (1 - r["short_kwh"] / total)), r


def test_winter_week_matches_team_document():
    # „4 × 23 + 170 = 262 kWh użytecznej pojemności. Z nastawą 38 kW wychodzi 296 kWh.”
    # Ten rachunek nie liczy ładowania w piątkowej przerwie, czyli wariant bez_przerwy_w_piatek.
    # Dokument liczył bez warsztatu, więc porównujemy z bilansem bez warsztatu (P0).
    assert close(g.required_battery_kwh(P0, True, friday_midday=False), 296, 0.5)
    p40 = g.with_changes(P0, {"sterownik.nastawa_kw": Z["limit_przylacza_kw"]})
    assert close(g.required_battery_kwh(p40, True, friday_midday=False), 262, 0.5)


# ---------------------------------------------------------------- 3. wzory

def test_daily_formulas():
    n, need = Z["autobusy"], Z["potrzeba_kwh_na_autobus"]
    sp, base, lim = C["nastawa_kw"], Z["budynek_bazowy_kw"], Z["limit_przylacza_kw"]
    worst = base + Z["skok_warsztatu_kw"]
    night, day = Z["okno_noc_h"], Z["okno_noc_i_poludnie_h"]
    hold, margin = C["podtrzymanie_pomiaru_h"], C["margines_bezpieczny_kw"]
    res, safe = g.table(), g.safe_table()

    assert close(res["tylko_noc"]["ctl"]["short_kwh"], n * need - (sp - base) * night, 0.05)
    assert close(res["zwykly_dzien"]["s67"]["short_kwh"], n * need - (lim - worst) * day, 0.05)
    assert close(res["tylko_noc"]["s10"]["short_kwh"], n * (need - Z["staly_podzial_kw"] * night), 0.05)

    quiet = safe["awaria_czujnika"]
    assert close(quiet["najgorszy"]["short_kwh"], n * need - (sp - worst) * day, 0.05)
    got_last = hold * (sp - base - margin) / n + (day - hold) * (sp - worst) / n
    assert close(quiet["ostatni_pomiar"]["short_kwh"], n * (need - got_last), 0.05)
    # profil: w godzinach warsztatu z historii (nastawa − najgorszy − margines), poza nimi (nastawa − baza − margines)
    busy = sum(b - a for a, b in C["historia_warsztatu_h"])
    got_profile = (busy * (sp - worst - margin) + (day - busy) * (sp - base - margin)) / n
    assert got_profile >= need                       # 3/3 ...
    assert close(got_profile - need, 2.2, 1e-9)      # ... ale tylko 2,2 kWh zapasu na autobus


def test_week_formulas():
    n, eff, days = Z["autobusy"], Z["sprawnosc_ladowania"], W["dni_robocze"]
    night, day = Z["okno_noc_h"], Z["okno_noc_i_poludnie_h"]
    midday = day - night
    per_h = (C["nastawa_kw"] - Z["budynek_bazowy_kw"]) / n * eff     # kWh do baterii na godzinę postoju
    wk = g.week_table(P0)                                             # wzory bez warsztatu

    # skrajny mróz: 170 kWh z baterii na dobę, deficyt 31,4 kWh; typowa zima: 150 kWh i 11,4 kWh
    for season, per_km in (("zima_mroz", Z["zuzycie_zima_kwh_km"]), ("zima_typowa", Z["zuzycie_zima_typowe_kwh_km"])):
        use = Z["przebieg_km"] * per_km
        deficit = use - per_h * day
        assert deficit > 0, season
        assert close(wk[season]["przerwa_codziennie"], (days - 1) * deficit + use - per_h * midday, 0.05)
        assert close(wk[season]["bez_przerwy_w_piatek"], (days - 1) * deficit + use, 0.05)
        assert close(wk[season]["bez_przerwy"], days * use - (days - 1) * per_h * night, 0.05)
    assert close(wk["zima_typowa"]["przerwa_codziennie"], 165.9, 0.05)
    assert g.week_table(P0)["zima_mroz"] == {name: g.required_battery_kwh(P0, True, **flags)
                                           for name, flags in g.WEEK_VARIANTS.items()}

    use = Z["przebieg_km"] * Z["zuzycie_kwh_km"]                      # 115 kWh, noc odrabia całą dobę
    assert close(wk["srednio"]["przerwa_codziennie"], use - per_h * midday, 0.05)
    assert close(wk["srednio"]["bez_przerwy_w_piatek"], use, 0.05)
    assert close(wk["srednio"]["bez_przerwy"], (days - 1) * (use - per_h * night) + use, 0.05)


def test_workshop_in_weekly_balance():
    # Punkt 6 planu z 25.11: warsztat 19:00–21:00 w dni robocze zabiera 9 kWh na autobus każdego wieczoru.
    # Deficyt z wieczorów od poniedziałku do czwartku przechodzi na piątek, więc gdy doba się nie domyka,
    # bateria rośnie o (dni_robocze − 1) × 9 = 36 kWh; piątkowy wieczór odrabia weekend.
    with_ws, without = g.week_table(P), g.week_table(P0)
    delta = (W["dni_robocze"] - 1) * WORKSHOP_KWH_PER_BUS
    assert close(delta, 36.0, 1e-9)
    for season in ("zima_typowa", "zima_mroz"):
        for name in g.WEEK_VARIANTS:
            assert close(with_ws[season][name], without[season][name] + delta, 0.05), (season, name)
    # średnio: z przerwą w południe noc odrabia dobę także z warsztatem, bez przerwy już nie
    assert with_ws["srednio"]["przerwa_codziennie"] == without["srednio"]["przerwa_codziennie"]
    assert with_ws["srednio"]["bez_przerwy_w_piatek"] == without["srednio"]["bez_przerwy_w_piatek"]
    assert close(with_ws["srednio"]["bez_przerwy"], without["srednio"]["bez_przerwy"] + delta, 0.05)
    # warsztat w weekend nic nie zmienia, bo weekend i tak odrabia deficyt
    weekend = g.with_changes(P, {"tydzien.warsztat_w_weekend": True})
    assert g.week_table(weekend)["zima_mroz"] == with_ws["zima_mroz"]
    # pobór budynku w tygodniu: warsztat tylko w swoich godzinach i w dni robocze
    assert g.week_building_kw(0, 19.0, P) == g.worst_building_kw(P)
    assert g.week_building_kw(0, 21.0, P) == Z["budynek_bazowy_kw"]
    assert g.week_building_kw(5, 19.0, P) == Z["budynek_bazowy_kw"]
    assert g.week_building_kw(0, 19.0, P0) == Z["budynek_bazowy_kw"]


def test_week_compared_with_real_batteries():
    # Solaris Urbino 12 electric: 260 do 350 kWh, rozładowanie 80% → 208 do 280 kWh użytecznej pojemności
    wk = g.week_table()
    usable = wk["uzyteczna_bateria_kwh"]
    assert usable == [208.0, 280.0]
    verdict = wk["wystarcza_bateria"]
    # z warsztatem: typowa zima domyka się z każdą baterią przy przerwie w każde południe (202 kWh),
    # bez piątkowej przerwy już tylko z największą (232 kWh)
    assert verdict["zima_typowa"] == {"przerwa_codziennie": "kazda", "bez_przerwy_w_piatek": "tylko_najwieksza",
                                      "bez_przerwy": "zadna"}
    # skrajny mróz z warsztatem: żadna bateria (302 kWh > 280 kWh); bez warsztatu tylko największa (266 kWh)
    assert verdict["zima_mroz"] == {"przerwa_codziennie": "zadna", "bez_przerwy_w_piatek": "zadna",
                                    "bez_przerwy": "zadna"}
    assert g.week_table(P0)["wystarcza_bateria"]["zima_mroz"]["przerwa_codziennie"] == "tylko_najwieksza"
    assert set(verdict["srednio"].values()) == {"kazda"}
    # werdykt zgadza się z symulacją tygodnia z prawdziwą baterią
    for season in g.SEASONS:
        for name, flags in g.WEEK_VARIANTS.items():
            for i, battery in enumerate(usable):
                closes = g.simulate_week(P, battery, season, **flags)["brak_na_kursy_kwh"] < 1e-6
                expected = verdict[season][name] == "kazda" or (verdict[season][name] == "tylko_najwieksza" and i == 1)
                assert closes == expected, (season, name, battery)
    assert g.battery_verdict(None, usable) == "zadna"       # tydzień, który się nie domyka
    assert g.battery_verdict(208.0, usable) == "kazda" and g.battery_verdict(280.0, usable) == "tylko_najwieksza"


def test_required_battery_is_tight():
    for winter in g.SEASONS:
        for flags in g.WEEK_VARIANTS.values():
            need = g.required_battery_kwh(P, winter, **flags)
            assert g.simulate_week(P, need + 1.0, winter, **flags)["brak_na_kursy_kwh"] < 1e-6
            assert g.simulate_week(P, need - 1.0, winter, **flags)["brak_na_kursy_kwh"] > 0.5


def test_week_cycle_repeats_and_weekend_refills():
    trace = []
    r = g.simulate_week(P, None, True, trace=trace)
    a, b = r["najglebszy_deficyt_kwh"][-2:]
    assert close(a, b, 1e-6)
    before_departure = W["wyjazd_h"] - P["stanowisko"]["krok_symulacji_h"]   # ostatni krok przed kursem
    monday = [row for row in trace if row["tydzien"] == 1 and row["dzien"] == 0
              and close(row["godzina"], before_departure, 1e-9)][0]
    assert max(monday["deficyt_kwh"]) < 1e-6        # w poniedziałek rano baterie znowu pełne


def test_week_trace_energy_balance():
    # Ślad tygodnia: deficyt maleje dokładnie o energię, która weszła do baterii, a zajezdnia trzyma nastawę.
    dt, eff = P["stanowisko"]["krok_symulacji_h"], Z["sprawnosc_ladowania"]
    trace = []
    g.simulate_week(P, None, "zima_typowa", trace=trace)
    before = [0.0] * Z["autobusy"]
    for row in trace:
        if row["stan"] == "zajezdnia":
            building = g.week_building_kw(row["dzien"], row["godzina"], P)
            assert building + sum(row["moc_kw"]) <= C["nastawa_kw"] + 1e-9, row
            for d0, d1, pw in zip(before, row["deficyt_kwh"], row["moc_kw"]):
                assert close(d0 - pw * eff * dt, d1, 1e-9), row       # pojazd nie dostaje mocy ponad potrzebę
        before = row["deficyt_kwh"]


def test_week_that_does_not_close_returns_none():
    # 4 autobusy zimą bez przerwy w południe: weekend nie odrabia deficytu z tygodnia
    q = g.with_changes(P, {"zajezdnia.autobusy": 4})
    assert g.required_battery_kwh(q, True, midday=False, friday_midday=False) is None
    d = g.simulate_week(q, None, True, midday=False, friday_midday=False)["najglebszy_deficyt_kwh"]
    assert d[-1] > d[-2] + 1.0


def test_sensitivity_consistent_with_core():
    import sensitivity as s
    rows = s.sensitivity()
    base = rows[0]
    assert base["zapas_zima_kwh_na_dobe"] == g.three_paths(P, True)["zapas_kwh_na_dobe"]
    assert base["bateria_zima_przerwa_codziennie_kwh"] == g.week_table()["zima_mroz"]["przerwa_codziennie"]
    # brak przerwy liczony przez zmianę godzin daje to samo co wariant tygodnia „bez_przerwy”
    no_break = next(r for r in rows if r["parametr"] == "przerwa_h" and r["wartosc"] == 0)
    for name in g.WEEK_VARIANTS:
        assert no_break[f"bateria_zima_{name}_kwh"] == base["bateria_zima_bez_przerwy_kwh"]
    night_only = ((C["nastawa_kw"] - Z["budynek_bazowy_kw"]) * Z["okno_noc_h"]
                  - Z["skok_warsztatu_kw"] * Z["skok_warsztatu_h"] - Z["autobusy"] * g.need_kwh(P))
    assert close(no_break["zapas_srednio_kwh_na_dobe"], night_only, 0.05)
    for r in rows[1:]:
        q = s.variant(P, r["parametr"], r["wartosc"])
        zq, wq = q["zajezdnia"], q["tydzien"]
        assert zq["okno_noc_h"] == 24 - wq["przyjazd_h"] + wq["wyjazd_h"], r
        assert zq["okno_noc_i_poludnie_h"] - zq["okno_noc_h"] == wq["przerwa_do_h"] - wq["przerwa_od_h"], r
        assert zq["limit_przylacza_kw"] - q["sterownik"]["nastawa_kw"] == Z["limit_przylacza_kw"] - C["nastawa_kw"]


def test_three_paths():
    avg, win = g.three_paths(P, False), g.three_paths(P, True)
    assert avg["miesci_sie_autobusow"] == 3 and win["miesci_sie_autobusow"] == 2
    assert avg["bufor_kwh_na_dobe"] == 0 and avg["potrzebne_przylacze_kw"] <= Z["limit_przylacza_kw"]
    headroom = Z["limit_przylacza_kw"] - C["nastawa_kw"]
    window = Z["okno_noc_i_poludnie_h"]
    workshop = Z["skok_warsztatu_kw"] * Z["skok_warsztatu_h"]                 # 30 kWh w roboczej dobie
    expected_kw = Z["budynek_bazowy_kw"] + (Z["autobusy"] * g.need_kwh(P, True) + workshop) / window + headroom
    assert win["potrzebne_przylacze_kw"] == math.ceil(expected_kw) == 50       # 49,6 kW
    expected_buffer = (Z["autobusy"] * g.need_kwh(P, True) + workshop
                       - (C["nastawa_kw"] - Z["budynek_bazowy_kw"]) * window)
    assert close(win["bufor_kwh_na_dobe"], expected_buffer, 0.05)             # 134,7 kWh na dobę
    assert avg["powod"] is None and win["powod"] is None
    typical = g.three_paths(P, "zima_typowa")
    assert typical["miesci_sie_autobusow"] == 2 and typical["potrzebne_przylacze_kw"] == 45   # 44,9 kW
    # bez warsztatu: liczby z przeglądu 24.11 (48 kW, 104,7 kWh, 43 kW)
    assert g.three_paths(P0, True)["potrzebne_przylacze_kw"] == 48
    assert g.three_paths(P0, True)["bufor_kwh_na_dobe"] == 104.7
    assert g.three_paths(P0, "zima_typowa")["potrzebne_przylacze_kw"] == 43


def test_three_paths_one_and_two_buses_hit_the_charger_limit():
    # Przy ładowarkach 15 kW (do 25.11) i bilansie bez warsztatu: 1 i 2 autobusy mają 33 kW wolnej mocy,
    # ale wyjście daje najwyżej 15 kW, więc energię ogranicza ładowarka (15 i 30 kW), a nie przyłącze.
    P = g.with_changes(P0, {"zajezdnia.maks_na_wyjscie_kw": 15})
    window, max_out = Z["okno_noc_i_poludnie_h"], 15
    free = C["nastawa_kw"] - Z["budynek_bazowy_kw"]
    for n, zapas_srednio, zapas_mroz in ((1, 82.2, 21.1), (2, 164.4, 42.2)):
        assert n * max_out < free
        assert close(g.daily_energy_kwh(P, n, window), n * max_out * window, 1e-9)
        for winter, zapas in ((False, zapas_srednio), (True, zapas_mroz)):
            r = g.three_paths(P, winter, n_bus=n)
            assert r["autobusy"] == n
            assert close(r["zapas_kwh_na_dobe"], n * max_out * window - n * g.need_kwh(P, winter), 0.05)
            assert r["zapas_kwh_na_dobe"] == zapas
            assert r["bufor_kwh_na_dobe"] == 0 and r["powod"] is None
            assert r["potrzebne_przylacze_kw"] <= Z["limit_przylacza_kw"]
    assert g.three_paths(P, False, n_bus=1)["potrzebne_przylacze_kw"] == 17                # 5 + 9,1 + 2 = 16,1 kW
    assert close(g.daily_energy_kwh(P, 3, window), free * window, 1e-9)                    # 3 autobusy: przyłącze
    # z ładowarką 30 kW już jeden autobus bierze 30 kW, więc limit wyjścia przestaje ograniczać 2 autobusy
    assert close(g.daily_energy_kwh(P0, 2, window), free * window, 1e-9)
    # z warsztatem: 2 h po 18 kW wolnej mocy zamiast 33 kW
    assert close(g.daily_energy_kwh(g.with_changes(P0, {"tydzien.warsztat_od_h": 19}), 3, window),
                 free * window - Z["skok_warsztatu_kw"] * Z["skok_warsztatu_h"], 1e-9)


def test_three_paths_charger_too_small():
    # Przy ładowarce 15 kW: 120 km w skrajny mróz to 226,7 kWh na autobus, czyli 16,2 kW przez 14 h
    P = g.with_changes(P0, {"zajezdnia.maks_na_wyjscie_kw": 15})
    q = g.with_changes(P, {"zajezdnia.przebieg_km": 120})
    window, max_out, n = Z["okno_noc_i_poludnie_h"], 15, Z["autobusy"]
    assert g.need_kwh(q, True) / window > max_out
    r = g.three_paths(q, True)
    assert r["potrzebne_przylacze_kw"] is None and r["bufor_kwh_na_dobe"] is None
    assert r["powod"] == "charger power too low"
    assert r["miesci_sie_autobusow"] == 0
    # dawna odpowiedź „56 kW”: po takiej rozbudowie nadal brakuje 50 kWh na dobę
    headroom = Z["limit_przylacza_kw"] - C["nastawa_kw"]
    bigger = g.with_changes(q, {"zajezdnia.limit_przylacza_kw": 56, "sterownik.nastawa_kw": 56 - headroom})
    after = g.three_paths(bigger, True)
    assert after["zapas_kwh_na_dobe"] == -50.0 and after["powod"] == "charger power too low"
    assert close(n * g.need_kwh(q, True) - n * max_out * window, 50.0, 0.05)
    # ten sam przebieg przy średnim zużyciu mieści się w mocy ładowarki
    assert g.three_paths(q, False)["powod"] is None
    # ładowarka 30 kW (decyzja z 25.11): ten sam przebieg ma odpowiedź, bo ograniczeniem jest przyłącze
    r30 = g.three_paths(g.with_changes(P0, {"zajezdnia.przebieg_km": 120}), True)
    assert r30["powod"] is None and r30["potrzebne_przylacze_kw"] == 56
    # ładowarka za mała zdarza się dopiero ponad 30 kW na pojazd przez całe okno
    far = g.with_changes(P0, {"zajezdnia.przebieg_km": 230})
    assert g.need_kwh(far, True) / window > Z["maks_na_wyjscie_kw"]
    assert g.three_paths(far, True)["powod"] == "charger power too low"


# ---------------------------------------------------------------- 4. moc umowna i zabezpieczenie

def test_protection_values():
    prot = g.protection_values(P)
    # 40 kW na 3 × 400 V to 57,7 A; zabezpieczenie 63 A wyłącza pewnie od 1,45 × 63 = 91,35 A, czyli 63,3 kW
    # bez sterownika ładowarka może mieć najwyżej (63,3 − 5) / 3 = 19,4 kW, a w godzinach warsztatu
    # (63,3 − 20) / 3 = 14,4 kW; ładowarka 30 kW bez sterownika zawsze wyłącza przyłącze
    assert prot == {"prad_przy_mocy_umownej_a": 57.7, "prog_wylaczenia_a": 91.35, "prog_wylaczenia_kw": 63.3,
                    "ladowarka_bez_sterowania_maks_kw": 19.4, "ladowarka_bez_sterowania_z_warsztatem_maks_kw": 14.4}
    assert Z["maks_na_wyjscie_kw"] > prot["ladowarka_bez_sterowania_maks_kw"]
    assert close(g.trip_kw(P), 63.29, 0.01)
    assert close(g.current_a(g.trip_kw(P), P), 91.35, 1e-9)
    assert close(g.current_a(50, P), 72.2, 0.05) and close(g.current_a(50, P) / 63, 1.15, 0.005)
    assert close(g.current_a(95, P), 137.1, 0.05)


def test_workshop_spike_exceeds_contracted_power_without_trip():
    spike = g.table()["skok_w_warsztacie"]
    s10 = spike["s10"]
    # 5 + 15 + 3 × 10 = 50 kW przez 2 h: 125% mocy umownej, 10 kW ponad limit, bez wyłączenia
    assert s10["peak_kw"] == 50.0 and not s10["trip"]
    assert (s10["przekroczenie_h"], s10["przekroczenie_kwh"]) == (2.0, 20.0)
    assert s10["ready"] == Z["autobusy"]
    assert close(s10["peak_kw"] / Z["limit_przylacza_kw"], 1.25, 1e-9)
    # bezpieczny stały podział i sterownik nie przekraczają mocy umownej
    assert (spike["s67"]["przekroczenie_h"], spike["s67"]["ready"]) == (0.0, 0)
    assert (spike["ctl"]["przekroczenie_h"], spike["ctl"]["ready"]) == (0.0, Z["autobusy"])


def test_small_exceedance_is_counted():
    # 5 + 6 + 3 × 10 = 41 kW: 1 kW ponad limit przez 2 h. Wykrywa próg przekroczenia przesunięty o kilka kW.
    sc = P["scenariusze_progowe"]["male_przekroczenie"]
    total = Z["budynek_bazowy_kw"] + sc["skok_warsztatu_kw"] + Z["autobusy"] * Z["staly_podzial_kw"]
    assert total == 41
    rows = g.threshold_table()["male_przekroczenie"]
    s10 = rows["s10"]
    assert s10["peak_kw"] == 41.0 and not s10["trip"] and s10["ready"] == Z["autobusy"]
    assert s10["przekroczenie_h"] == Z["skok_warsztatu_h"] == 2
    assert s10["przekroczenie_kwh"] == (total - Z["limit_przylacza_kw"]) * Z["skok_warsztatu_h"] == 2.0
    for m in ("s67", "ctl"):
        assert rows[m]["przekroczenie_h"] == 0 and rows[m]["przekroczenie_kwh"] == 0, m
    assert rows["ctl"]["peak_kw"] == C["nastawa_kw"]


def test_uncontrolled_chargers_trip_the_connection():
    # trzy ładowarki po 30 kW plus budynek: 95 kW, 137 A, ponad 1,45 × 63 A → wyłączenie w pierwszym kroku
    assert Z["maks_na_wyjscie_kw"] == 30
    r = g.threshold_table()["bez_sterowania"]["bez"]
    assert r["peak_kw"] == 95.0 and r["trip"]
    assert g.threshold_table()["bez_sterowania_z_warsztatem"]["bez"]["peak_kw"] == 110.0
    # ładowarki 15 kW bez sterownika: przy samym biurze tylko przekroczenie, w godzinach warsztatu wyłączenie
    sc15 = {**P["scenariusze_progowe"]["bez_sterowania"], "moc_ladowarki_kw": 15}
    quiet = g.simulate(g.UNCONTROLLED, sc15, P)
    assert not quiet.trip and quiet.peak_kw == 50.0 and quiet.przekroczenie_h > 0
    busy = g.simulate(g.UNCONTROLLED, {**sc15, "warsztat": True}, P)
    assert busy.trip and busy.peak_kw == 65.0
    assert (r["ready"], r["short_kwh"], r["dostarczono_proc"]) == (0, 383.4, 0)
    assert (r["przekroczenie_h"], r["przekroczenie_kwh"]) == (0.0, 0.0)


def test_trip_threshold_within_one_kw():
    # próg wyłączenia to 63,3 kW: 63 kW jeszcze nie wyłącza, 64 kW już tak. Wykrywa próg przesunięty o 5 kW.
    base, n = Z["budynek_bazowy_kw"], Z["autobusy"]
    for total, trips in ((63.0, False), (64.0, True), (58.0, False), (69.0, True)):
        sc = {**P["scenariusze_progowe"]["bez_sterowania"], "moc_ladowarki_kw": (total - base) / n}
        r = g.simulate(g.UNCONTROLLED, sc, P)
        assert close(r.peak_kw, total, 0.01) and r.trip == trips, total
        assert (r.przekroczenie_h > 0) == (not trips), total
        assert (r.ready == n) == (not trips), total


# ---------------------------------------------------------------- 5. niezmienniki

def run_all(p):
    """Wszystkie scenariusze × tryby (dla ctl każdy wariant trybu bezpiecznego), ze śladem kroków."""
    scs = {**g.all_scenarios(p), "male_przekroczenie": p["scenariusze_progowe"]["male_przekroczenie"]}
    for name, sc in scs.items():
        for mode in g.MODES:
            for safe_mode in (list(p["tryby_bezpieczne"]) if mode == "ctl" else [None]):
                trace = []
                r = g.simulate(mode, sc, p, safe_mode=safe_mode, trace=trace)
                yield (name, mode, safe_mode), r, trace


def test_step_invariants():
    dt, need, lim = P["stanowisko"]["krok_symulacji_h"], Z["potrzeba_kwh_na_autobus"], Z["limit_przylacza_kw"]
    trip_kw = g.trip_kw(P)
    for key, r, trace in run_all(P):
        energy = [0.0] * Z["autobusy"]
        over_h = over_kwh = 0.0
        for row in trace:
            assert all(0.0 <= x <= Z["maks_na_wyjscie_kw"] + 1e-9 for x in row["moc_kw"]), key
            assert all(present or x == 0.0 for present, x in zip(row["obecne"], row["moc_kw"])), key
            assert close(row["pobor_kw"], row["budynek_kw"] + sum(row["moc_kw"]), 1e-9), key
            over = row["pobor_kw"] > lim + 1e-6
            assert row["przekroczenie"] == over, key
            assert row["wylaczenie"] == (row["pobor_kw"] > trip_kw + 1e-6), key
            if row["wylaczenie"]:
                assert row is trace[-1] and r.trip, key           # wyłączenie kończy ładowanie
            else:
                if over:                                          # przekroczenie: ładowanie trwa
                    over_h += dt
                    over_kwh += (row["pobor_kw"] - lim) * dt
                energy = [e + x * dt for e, x in zip(energy, row["moc_kw"])]
        assert r.trip == trace[-1]["wylaczenie"], key
        assert close(over_h, r.przekroczenie_h, 0.006) and close(over_kwh, r.przekroczenie_kwh, 0.051), key
        if key[1] == "s67":                                       # bezpieczny stały podział nigdy ponad limit
            assert r.przekroczenie_h == 0, key
        assert all(close(e, x, 0.051) for e, x in zip(energy, r.energy_kwh)), key   # bilans energii
        assert all(e <= need + 1e-6 for e in energy), key                          # nikt ponad potrzebę
        assert r.peak_kw == round(max(row["pobor_kw"] for row in trace), 2), key


def test_controller_holds_setpoint():
    winter_need = round(g.need_kwh(P, winter=True), 1)
    for p in (P, g.with_changes(P, {"zajezdnia.potrzeba_kwh_na_autobus": winter_need})):
        for name, sc in g.all_scenarios(p).items():
            if sc["czujnik"]:
                r = g.simulate("ctl", sc, p)
                assert not r.trip and r.peak_kw <= C["nastawa_kw"] + 1e-6, name
                assert r.przekroczenie_h == 0 and r.przekroczenie_kwh == 0, name


def test_last_reading_is_remembered_until_the_sensor_fails():
    # czujnik psuje się w trakcie pracy warsztatu: wariant ostatni_pomiar bierze 20 kW sprzed awarii + margines
    sc = {**P["scenariusze_awarii"]["awaria_i_warsztat_jak_zwykle"], "awaria_od_h": 1}
    trace = []
    g.simulate("ctl", sc, P, safe_mode="ostatni_pomiar", trace=trace)
    first_safe = next(row for row in trace if row["stan"] == "safe")
    assert first_safe["t_h"] == 1
    assert first_safe["budynek_przyjety_kw"] == g.worst_building_kw(P) + C["margines_bezpieczny_kw"]


def test_profile_without_history_falls_back_to_worst_case():
    p = g.with_changes(P, {"sterownik.historia_warsztatu_h": None})
    for sc in g.all_scenarios(p).values():
        if not sc["czujnik"]:
            assert g.simulate("ctl", sc, p, "profil") == g.simulate("ctl", sc, p, "najgorszy")


def test_allocate_caps_and_splits():
    assert g.allocate(40, 5, [True, True, True], 15) == [35 / 3] * 3
    assert g.allocate(40, 5, [True, True, False], 15) == [15, 15, 0]
    assert g.allocate(40, 45, [True, True, True], 15) == [0, 0, 0]
    assert g.allocate(38, 5, [True, True, True], 15) == [11, 11, 11]


def test_allocate_properties():
    rnd = random.Random(1)
    for _ in range(2000):
        n = rnd.randint(1, 6)
        needs = [rnd.random() < 0.7 for _ in range(n)]
        limit, building, cap = rnd.uniform(0, 60), rnd.uniform(0, 30), rnd.uniform(1, 20)
        a = g.allocate(limit, building, needs, cap)
        assert sum(a) <= max(0.0, limit - building) + 1e-9
        assert all(0.0 <= x <= cap for x in a)
        assert all(x == 0.0 for x, nd in zip(a, needs) if not nd)
        on = [x for x, nd in zip(a, needs) if nd]
        assert not on or max(on) == min(on)                  # równy podział


def test_allocate_returns_unused_power_to_the_others():
    # pojazd, który przyjmie tylko 2 kW, oddaje resztę swojej części pozostałym: 33 kW = 2 + 15,5 + 15,5
    assert g.allocate(38, 5, [True, True, True], 30, [2, 30, 30]) == [2, 15.5, 15.5]
    # limit wyjścia działa dalej: 2 + 12 + 12, reszty nikt nie może wziąć
    assert g.allocate(38, 5, [True, True, True], 12, [2, 30, 30]) == [2, 12, 12]
    # pojazd bez potrzeby nie dostaje nic, nawet gdy mógłby przyjąć
    assert g.allocate(38, 5, [False, True, True], 30, [30, 30, 30]) == [0, 16.5, 16.5]
    assert g.allocate(38, 5, [True, True, True], 30, [0, 0, 0]) == [0, 0, 0]
    rnd = random.Random(2)
    for _ in range(2000):
        n = rnd.randint(1, 6)
        needs = [rnd.random() < 0.7 for _ in range(n)]
        takes = [rnd.choice((0.0, rnd.uniform(0, 5), rnd.uniform(0, 40))) for _ in range(n)]
        limit, building, cap = rnd.uniform(0, 60), rnd.uniform(0, 30), rnd.uniform(1, 20)
        a = g.allocate(limit, building, needs, cap, takes)
        free = max(0.0, limit - building)
        own = [min(cap, t) if nd else 0.0 for nd, t in zip(needs, takes)]      # własny limit pojazdu
        assert sum(a) <= free + 1e-9
        assert all(0.0 <= x <= lim + 1e-12 for x, lim in zip(a, own))
        # nic nie leży odłogiem: albo cała wolna moc rozdana, albo każdy pojazd jest na własnym limicie
        assert close(sum(a), free, 1e-9) or all(close(x, lim, 1e-9) for x, lim in zip(a, own))
        # równo: kto dostał mniej niż najwięcej, ten jest na własnym limicie
        assert all(close(x, max(a), 1e-9) or close(x, lim, 1e-9) for x, lim in zip(a, own))


def test_controller_leaves_no_free_power_while_a_vehicle_can_take_it():
    # W każdym kroku sterownik z działającym czujnikiem albo trzyma nastawę, albo każdy obecny, nienaładowany
    # pojazd dostaje tyle, ile może wziąć. Późny powrót: gdy autobusy 1 i 2 kończą, ich resztę bierze autobus 3.
    dt, need, cap = P["stanowisko"]["krok_symulacji_h"], Z["potrzeba_kwh_na_autobus"], Z["maks_na_wyjscie_kw"]
    handed_over = False
    for name, sc in g.scenarios(P, "scenariusze").items():
        if not sc["czujnik"]:
            continue
        trace = []
        g.simulate("ctl", sc, P, trace=trace)
        for row in trace:
            limits = [min(cap, (need - e) / dt) if here else 0.0 for here, e in zip(row["obecne"], row["energia_kwh"])]
            at_limit = all(close(pw, lim, 1e-9) for pw, lim in zip(row["moc_kw"], limits))
            assert close(row["pobor_kw"], C["nastawa_kw"], 1e-9) or at_limit, (name, row["t_h"])
            charging = [pw for pw in row["moc_kw"] if pw > 0]
            if name == "pozny_powrot" and charging and max(charging) > min(charging) + 1e-9:
                handed_over = True
    assert handed_over      # w późnym powrocie jest krok z nierównym podziałem na korzyść autobusu 3


def test_timestep_independence():
    fine = g.with_changes(P, {"stanowisko.krok_symulacji_h": 5 / 60})
    for coarse_t, fine_t in ((g.table(P), g.table(fine)), (g.safe_table(P), g.safe_table(fine)),
                             (g.threshold_table(P), g.threshold_table(fine))):
        for sc, cols in coarse_t.items():
            for m, a in cols.items():
                b = fine_t[sc][m]
                assert (a["ready"], a["trip"]) == (b["ready"], b["trip"]), (sc, m)
                assert close(a["short_kwh"], b["short_kwh"], 0.5), (sc, m)
                assert close(a["przekroczenie_h"], b["przekroczenie_h"], 0.01), (sc, m)
                assert close(a["przekroczenie_kwh"], b["przekroczenie_kwh"], 0.1), (sc, m)
    wa, wb = g.week_table(P), g.week_table(fine)
    assert wa["wystarcza_bateria"] == wb["wystarcza_bateria"]
    for season in g.SEASONS:
        for v, x in wa[season].items():
            assert close(x, wb[season][v], 0.5), (season, v)


def test_bench_values():
    b, s = g.bench_values(P), P["stanowisko"]
    # „Nastawa 38 kW (0,95 A na stanowisku)”; wyjście 30 kW = 0,75 A; biuro 0,125 A; warsztat 0,375 A
    assert (b["nastawa_a"], b["wyjscie_maks_a"], b["biuro_a"], b["warsztat_a"]) == (0.95, 0.75, 0.125, 0.375)
    assert (b["bez_laptopa_kw_na_wyjscie"], b["bez_laptopa_a_na_wyjscie"]) == (6.0, 0.15)
    # limit sumy wyjść w firmware (ochrona zasilacza) nie obcina sterownika w zwykłej pracy
    assert b["nastawa_a"] - b["biuro_a"] <= s["maks_suma_wyjsc_a"]
    assert s["limit_a"] < s["zasilacz_a"]


def test_params_consistent():
    assert Z["potrzeba_kwh_na_autobus"] == round(g.need_kwh(P), 1) == 127.8   # 100 × 1,15 / 0,9, bez zaokrąglania do 128
    assert Z["okno_noc_h"] == 24 - W["przyjazd_h"] + W["wyjazd_h"]
    assert Z["okno_noc_i_poludnie_h"] - Z["okno_noc_h"] == W["przerwa_do_h"] - W["przerwa_od_h"]
    assert Z["budynek_bazowy_kw"] < C["nastawa_kw"] < Z["limit_przylacza_kw"]
    s = P["stanowisko"]
    assert close(s["limit_a"] * s["skala_kw_na_amper"], Z["limit_przylacza_kw"], 1e-9)
    assert C["tryb_bezpieczny"] in P["tryby_bezpieczne"]
    # przetrzymanie odczytu na stanowisku krótsze niż w zajezdni (kryterium „tryb bezpieczny w ciągu 3 s”)
    assert 0 < C["przetrzymanie_odczytu_stanowisko_s"] < C["przetrzymanie_odczytu_s"]
    # moc umowna mieści się w prądzie znamionowym zabezpieczenia, a próg wyłączenia leży wyżej
    assert g.current_a(Z["limit_przylacza_kw"], P) <= Z["zabezpieczenie_przedlicznikowe_a"]
    assert Z["limit_przylacza_kw"] < g.trip_kw(P)
    assert Z["zuzycie_kwh_km"] < Z["zuzycie_zima_typowe_kwh_km"] < Z["zuzycie_zima_kwh_km"]
    assert 0 < Z["glebokosc_rozladowania"] <= 1
    assert Z["bateria_nominalna_kwh"] == sorted(Z["bateria_nominalna_kwh"]) and len(Z["bateria_nominalna_kwh"]) == 2
    assert set(g.scenarios(P, "scenariusze_progowe")) == {"male_przekroczenie", "bez_sterowania",
                                                         "bez_sterowania_z_warsztatem"}
    # moc ładowarki jest w jednym miejscu: żaden scenariusz nie podaje własnej
    for group in ("scenariusze", "scenariusze_awarii", "scenariusze_progowe", "scenariusze_demo"):
        assert all("moc_ladowarki_kw" not in sc for sc in g.scenarios(P, group).values()), group
    # warsztat w tygodniu zaczyna się wtedy, kiedy w scenariuszu skoku i w historii profilu (przyjazd + 0 h)
    assert W["warsztat_od_h"] == W["przyjazd_h"] + C["historia_warsztatu_h"][0][0]
    for sc in g.all_scenarios(P).values():
        assert sc.get("warsztat_od_h", 0) + Z["skok_warsztatu_h"] <= sc["okno_h"]


# ---------------------------------------------------------------- 6. dwie osie czasu

def with_workshop(start_h, length_h=None):
    changes = {"tydzien.warsztat_od_h": start_h}
    if length_h is not None:
        changes["zajezdnia.skok_warsztatu_h"] = length_h
    return g.with_changes(P, changes)


def test_workshop_hours_on_the_clock_become_window_time():
    # zajezdnia referencyjna: noc 19:00–06:00 to czas okna 0–11, przerwa 11:00–14:00 to czas okna 11–14
    assert g.workshop_window_h(P) == C["historia_warsztatu_h"] == [[0, 2]]
    assert g.workshop_h_per_day(P) == Z["skok_warsztatu_h"]
    assert g.workshop_window_h(P0) == [] and g.workshop_h_per_day(P0) == 0
    for start, length, spans in (
        (12, 2, [[12, 14]]),        # w przerwie w południe: czas okna = 11 h nocy + 1 h
        (18, 2, [[0, 1]]),          # zaczyna przed przyjazdem: liczy się tylko godzina wspólna z postojem
        (5, 2, [[10, 11]]),         # kończy po wyjeździe: tylko 05:00–06:00
        (23, 2, [[4, 6]]),          # przez północ
        (15, 2, []),                # w czasie kursów: nic nie zabiera ładowaniu
        (8, 8, [[11, 14]]),         # warsztat dzienny 08:00–16:00: wspólna jest tylko przerwa w południe
        (10, 10, [[0, 1], [11, 14]]),   # 10:00–20:00: przerwa w południe i pierwsza godzina nocy
    ):
        q = with_workshop(start, length)
        assert g.workshop_window_h(q) == spans, (start, length)
        assert close(g.workshop_h_per_day(q), sum(b - a for a, b in spans), 1e-9)
        # energia doby i trzy ścieżki liczą tylko godziny wspólne z postojem
        free, hours = C["nastawa_kw"] - Z["budynek_bazowy_kw"], sum(b - a for a, b in spans)
        assert close(g.daily_energy_kwh(q, 3, Z["okno_noc_i_poludnie_h"]),
                     free * Z["okno_noc_i_poludnie_h"] - Z["skok_warsztatu_kw"] * hours, 1e-9), (start, length)
    assert g.three_paths(with_workshop(15), True) == g.three_paths(P0, True)


def test_window_time_and_hourly_profile():
    assert [g.window_time(h, P) for h in (19, 23.5, 0, 5.75, 6, 10.75, 11, 13.75, 14, 18.75)] == \
        [0, 4.5, 5, 10.75, None, None, 11, 13.75, None, None]
    base, worst = Z["budynek_bazowy_kw"], g.worst_building_kw(P)
    # historia z warsztatem w przerwie w południe (czas okna 12–14) trafia na godziny 12 i 13 zegara
    midday = g.hourly_profile(g.with_changes(P, {"sterownik.historia_warsztatu_h": [[12, 14]]}))
    assert [h for h, kw in enumerate(midday) if kw == worst] == [12, 13]
    assert all(kw == base for h, kw in enumerate(midday) if h not in (12, 13))
    # warsztat 19:30–21:30: godzina zegara bierze najwyższy pobór ze swoich kroków, więc 19, 20 i 21
    half = g.hourly_profile(g.with_changes(P, {"sterownik.historia_warsztatu_h": [[0.5, 2.5]]}))
    assert [h for h, kw in enumerate(half) if kw == worst] == [19, 20, 21]


def test_week_workshop_across_midnight():
    q = with_workshop(23)                           # 23:00–01:00 w dni robocze
    base, worst = Z["budynek_bazowy_kw"], g.worst_building_kw(P)
    assert g.week_building_kw(0, 23.5, q) == worst and g.week_building_kw(1, 0.5, q) == worst
    assert g.week_building_kw(1, 1.0, q) == base
    assert g.week_building_kw(0, 0.5, q) == base    # w niedzielę wieczorem warsztat nie pracował
    assert g.week_building_kw(4, 23.5, q) == worst and g.week_building_kw(5, 0.5, q) == worst   # piątek → sobota
    assert g.week_building_kw(5, 23.5, q) == base
    # w bilansie tygodnia zabiera tyle samo co warsztat 19:00–21:00: cztery wieczory po 2 h przed piątkiem
    assert g.week_table(q)["zima_mroz"] == g.week_table(P)["zima_mroz"]


# ---------------------------------------------------------------- 7. harmonogram na zegarze i procent energii

def test_timer_schedule_reference():
    # Harmonogram na zegarze: w zwykłych godzinach warsztatu (19:00–21:00) 3 × 6,67 kW jak s67,
    # poza nimi (40 − 5) / 3 = 11,67 kW na autobus. Bez pomiaru i bez zapasu, tak jak s67.
    n, need, lim = Z["autobusy"], Z["potrzeba_kwh_na_autobus"], Z["limit_przylacza_kw"]
    base, worst = Z["budynek_bazowy_kw"], g.worst_building_kw(P)
    busy_h = sum(b - a for a, b in C["historia_warsztatu_h"])
    assert close(g.fixed_split_kw("zegar", 0.0, P), (lim - worst) / n, 1e-12) and g.fixed_split_kw("zegar", 0.0, P) == \
        g.fixed_split_kw("s67", 0.0, P)
    assert close(g.fixed_split_kw("zegar", busy_h, P), (lim - base) / n, 1e-12)
    assert g.fixed_split_kw("s10", 5.0, P) == Z["staly_podzial_kw"]
    res = g.table()
    assert all("zegar" in cols and list(cols) == list(g.MODES) for cols in res.values())

    # zwykły dzień, skok w warsztacie o zwykłej porze, późny powrót, awaria czujnika: 3/3 bez przekroczenia,
    # pobór dochodzi dokładnie do mocy umownej (harmonogram nie zostawia zapasu)
    for sc in ("zwykly_dzien", "skok_w_warsztacie", "pozny_powrot", "awaria_czujnika"):
        r = res[sc]["zegar"]
        assert (r["ready"], r["dostarczono_proc"], r["przekroczenie_h"], r["peak_kw"]) == (n, 100, 0.0, lim), sc
    # czujnik nie gra roli: harmonogram niczego nie mierzy
    assert res["awaria_czujnika"]["zegar"] == res["zwykly_dzien"]["zegar"]
    # sama noc: 2 h po 6,67 kW i 9 h po 11,67 kW to 118,3 kWh na autobus, mniej niż sterownik (121 kWh)
    night = res["tylko_noc"]["zegar"]
    per_bus = busy_h * (lim - worst) / n + (Z["okno_noc_h"] - busy_h) * (lim - base) / n
    assert close(night["short_kwh"], n * (need - per_bus), 0.05) and night["ready"] == 0
    assert night["dostarczono_proc"] == 93 < res["tylko_noc"]["ctl"]["dostarczono_proc"] == 95

    # warsztat o innej porze niż zwykle: harmonogram o nim nie wie i ładuje pełnym podziałem,
    # 5 + 15 + 35 = 55 kW przez 2 h (137,5% mocy umownej, 30 kWh ponad limit), więcej niż stały 3×10 kW
    odd = res["warsztat_o_innej_porze"]
    assert (odd["zegar"]["peak_kw"], odd["zegar"]["przekroczenie_h"], odd["zegar"]["przekroczenie_kwh"]) == (55.0, 2.0, 30.0)
    assert close(odd["zegar"]["peak_kw"], worst + (lim - base), 1e-9) and not odd["zegar"]["trip"]
    assert odd["zegar"]["peak_kw"] > odd["s10"]["peak_kw"] == 50.0
    # sterownik mierzy, więc trzyma nastawę i ładuje wszystkie trzy; bezpieczny stały podział trzyma limit, ale 0/3
    assert (odd["ctl"]["ready"], odd["ctl"]["przekroczenie_h"], odd["ctl"]["peak_kw"]) == (n, 0.0, C["nastawa_kw"])
    assert (odd["s67"]["ready"], odd["s67"]["przekroczenie_h"]) == (0, 0.0)
    # ten sam warsztat co w scenariuszu awarii czujnika o nietypowej porze
    assert P["scenariusze"]["warsztat_o_innej_porze"]["warsztat_od_h"] == \
        P["scenariusze_awarii"]["awaria_i_warsztat_o_innej_porze"]["warsztat_od_h"]


def test_timer_schedule_edge_cases():
    # bez historii harmonogram nie zna godzin warsztatu, więc zostaje bezpieczny stały podział
    no_history = g.with_changes(P, {"sterownik.historia_warsztatu_h": None})
    for sc in g.scenarios(P, "scenariusze").values():
        assert g.simulate("zegar", sc, no_history) == g.simulate("s67", sc, no_history)
    # ładowarka nie da więcej, niż ma, a budynek większy od mocy umownej nie daje ujemnej mocy
    small = g.with_changes(P, {"zajezdnia.maks_na_wyjscie_kw": 5})
    assert [g.fixed_split_kw(m, 5.0, small) for m in g.FIXED_SPLITS] == [5, 5, 5]
    heavy = g.with_changes(P, {"zajezdnia.budynek_bazowy_kw": 45})
    assert g.fixed_split_kw("s67", 0.0, heavy) == g.fixed_split_kw("zegar", 5.0, heavy) == 0.0
    r = g.simulate("s67", P["scenariusze"]["zwykly_dzien"], heavy)
    assert r.dostarczono_proc == 0 and min(r.energy_kwh) == 0.0


def results_with_ready_count(node, path=""):
    """Wszystkie słowniki z liczbą gotowych pojazdów w zagnieżdżonym wyniku."""
    if isinstance(node, dict):
        if any(key in node for key in ("ready", "gotowe", "miesci_sie_autobusow")):
            yield path, node
        for key, value in node.items():
            yield from results_with_ready_count(value, f"{path}/{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from results_with_ready_count(value, f"{path}[{i}]")


def test_ready_count_always_comes_with_percent_of_energy():
    # Każdy wynik z liczbą gotowych pojazdów ma obok procent dostarczonej energii (0–100).
    found = list(results_with_ready_count(g.expected_results()))
    paths = {path for path, _ in found}
    assert {"/wyniki/tylko_noc/ctl", "/progi/bez_sterowania/bez", "/tryb_bezpieczny/awaria_czujnika/profil",
            "/sciezki/zima_mroz", "/przypadki/autobusy_szkolne/rano",
            "/przypadki/przewoznik_ciezarowek/sciezki/srednio"} <= paths and len(found) >= 60
    for path, row in found:
        assert isinstance(row.get("dostarczono_proc"), int) and 0 <= row["dostarczono_proc"] <= 100, path
    # trzy ścieżki: procent z bilansu doby zgadza się z symulacją doby z warsztatem o zwykłej porze
    for season in g.SEASONS:
        path = g.three_paths(P, season)
        day = g.with_changes(P, {"zajezdnia.potrzeba_kwh_na_autobus": round(g.need_kwh(P, season), 1)})
        assert path["dostarczono_proc"] == g.simulate("ctl", P["scenariusze"]["skok_w_warsztacie"], day).dostarczono_proc
    assert [g.three_paths(P, s)["dostarczono_proc"] for s in g.SEASONS] == [100, 86, 76]
