"""Testy rdzenia. Uruchom w katalogu sim/: pytest -q

1. Wyniki wzorcowe: symulacja daje liczby z data/expected_results.json.
2. Tabele zespołu: arkusz „Model energetyczny” (nastawa równa limitowi 40 kW) i liczby
   z dokumentu „Ocena z 24.11: odpowiedź i decyzje” (nastawa 38 kW, tryb bezpieczny, zima).
3. Wzory liczone ręcznie, bez pętli symulacji: doba, tryb bezpieczny, tydzień, trzy ścieżki.
4. Niezmienniki: limity mocy, nieobecny autobus nie ładuje, bilans energii, krok 5 min daje te same wyniki.
"""
import json
import math
import random
from pathlib import Path

import gridlight_sim as g

ROOT = Path(__file__).resolve().parent.parent
EXPECTED_ALL = json.loads((ROOT / "data" / "expected_results.json").read_text(encoding="utf-8"))
EXPECTED = EXPECTED_ALL["wyniki"]

P = g.load_params()
Z, C, W = P["zajezdnia"], P["sterownik"], P["tydzien"]


def close(a, b, tol):
    return abs(a - b) <= tol


# ---------------------------------------------------------------- 1. wyniki wzorcowe

def test_table_matches_expected():
    assert g.table() == EXPECTED


def test_other_tables_match_expected():
    exp = g.expected_results()
    for key in ("tryb_bezpieczny", "tydzien", "sciezki", "stanowisko", "arkusz_40kw"):
        assert exp[key] == EXPECTED_ALL[key], key


# ---------------------------------------------------------------- 2. tabele zespołu

# arkusz „Model energetyczny”, zakładka scenariusze: (gotowe, brak kWh, wyłącza)
SHEET_40KW = {
    ("zwykly_dzien", "s10"): (3, 0.0, False), ("zwykly_dzien", "s67"): (0, 104.0, False),
    ("zwykly_dzien", "ctl"): (3, 0.0, False),
    ("tylko_noc", "s10"): (0, 54.0, False), ("tylko_noc", "s67"): (0, 164.0, False),
    ("tylko_noc", "ctl"): (3, 0.0, False),
    ("skok_w_warsztacie", "s10"): (0, 384.0, True), ("skok_w_warsztacie", "s67"): (0, 104.0, False),
    ("skok_w_warsztacie", "ctl"): (3, 0.0, False),
    ("pozny_powrot", "s10"): (2, 18.0, False), ("pozny_powrot", "s67"): (0, 124.0, False),
    ("pozny_powrot", "ctl"): (3, 0.0, False),
    ("awaria_czujnika", "s10"): (3, 0.0, False), ("awaria_czujnika", "s67"): (0, 104.0, False),
    ("awaria_czujnika", "ctl"): (0, 104.0, False),
}

# dokument „Ocena z 24.11”, tabela trybu bezpiecznego: (gotowe albo None, brak kWh albo None, wyłącza)
SAFE_24_11 = {
    ("awaria_czujnika", "s10"): (3, None, False),
    ("awaria_czujnika", "najgorszy"): (0, 132.0, False),
    ("awaria_czujnika", "ostatni_pomiar"): (0, 126.0, False),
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


def test_sheet_reproduced_with_setpoint_at_limit():
    res = g.table(g.sheet_params(P))
    for (sc, m), expected in SHEET_40KW.items():
        r = res[sc][m]
        assert (r["ready"], r["short_kwh"], r["trip"]) == expected, (sc, m, r)


def test_safe_mode_table_matches_team_document():
    res = g.safe_table()
    assert len(res) * len(next(iter(res.values()))) == len(SAFE_24_11)
    for (sc, col), (ready, short, trip) in SAFE_24_11.items():
        r = res[sc][col]
        assert r["trip"] == trip, (sc, col, r)
        if ready is not None:
            assert r["ready"] == ready, (sc, col, r)
        if short is not None:
            assert r["short_kwh"] == short, (sc, col, r)


def test_setpoint_results_match_team_document():
    res = g.table()
    # „Z nastawą 38 kW symulacja daje w nocy 0/3 i brak 21 kWh”
    assert (res["tylko_noc"]["ctl"]["ready"], res["tylko_noc"]["ctl"]["short_kwh"]) == (0, 21.0)
    # „zwykły dzień 3/3 z zapasem 20%, skok w warsztacie 3/3, późny powrót 3/3”
    for sc in ("zwykly_dzien", "skok_w_warsztacie", "pozny_powrot"):
        assert res[sc]["ctl"]["ready"] == Z["autobusy"], sc
    available = (C["nastawa_kw"] - Z["budynek_bazowy_kw"]) * Z["okno_noc_i_poludnie_h"]
    assert close(available / (Z["autobusy"] * Z["potrzeba_kwh_na_autobus"]) - 1, 0.20, 0.005)


def test_winter_week_matches_team_document():
    # „4 × 23 + 170 = 262 kWh użytecznej pojemności. Z nastawą 38 kW wychodzi 296 kWh.”
    # Ten rachunek nie liczy ładowania w piątkowej przerwie, czyli wariant bez_przerwy_w_piatek.
    assert close(g.required_battery_kwh(P, True, friday_midday=False), 296, 0.5)
    p40 = g.with_changes(P, {"sterownik.nastawa_kw": Z["limit_przylacza_kw"]})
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
    assert close(got_profile - need, 2.0, 1e-9)      # ... ale tylko 2 kWh zapasu na autobus


def test_week_formulas():
    n, eff, days = Z["autobusy"], Z["sprawnosc_ladowania"], W["dni_robocze"]
    night, day = Z["okno_noc_h"], Z["okno_noc_i_poludnie_h"]
    midday = day - night
    per_h = (C["nastawa_kw"] - Z["budynek_bazowy_kw"]) / n * eff     # kWh do baterii na godzinę postoju
    wk = g.week_table()

    use = Z["przebieg_km"] * Z["zuzycie_zima_kwh_km"]                 # 170 kWh z baterii na dobę
    deficit = use - per_h * day                                        # 31,4 kWh na dobę
    assert close(wk["zima"]["przerwa_codziennie"], (days - 1) * deficit + use - per_h * midday, 0.05)
    assert close(wk["zima"]["bez_przerwy_w_piatek"], (days - 1) * deficit + use, 0.05)
    assert close(wk["zima"]["bez_przerwy"], days * use - (days - 1) * per_h * night, 0.05)

    use = Z["przebieg_km"] * Z["zuzycie_kwh_km"]                      # 115 kWh, noc odrabia całą dobę
    assert close(wk["srednio"]["przerwa_codziennie"], use - per_h * midday, 0.05)
    assert close(wk["srednio"]["bez_przerwy_w_piatek"], use, 0.05)
    assert close(wk["srednio"]["bez_przerwy"], (days - 1) * (use - per_h * night) + use, 0.05)


def test_required_battery_is_tight():
    for winter in (False, True):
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
    assert base["bateria_zima_przerwa_codziennie_kwh"] == g.week_table()["zima"]["przerwa_codziennie"]
    # brak przerwy liczony przez zmianę godzin daje to samo co wariant tygodnia „bez_przerwy”
    no_break = next(r for r in rows if r["parametr"] == "przerwa_h" and r["wartosc"] == 0)
    for name in g.WEEK_VARIANTS:
        assert no_break[f"bateria_zima_{name}_kwh"] == base["bateria_zima_bez_przerwy_kwh"]
    night_only = (C["nastawa_kw"] - Z["budynek_bazowy_kw"]) * Z["okno_noc_h"] - Z["autobusy"] * g.need_kwh(P)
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
    expected_kw = Z["budynek_bazowy_kw"] + Z["autobusy"] * g.need_kwh(P, True) / window + headroom
    assert win["potrzebne_przylacze_kw"] == math.ceil(expected_kw) == 48       # 47,5 kW
    expected_buffer = Z["autobusy"] * g.need_kwh(P, True) - (C["nastawa_kw"] - Z["budynek_bazowy_kw"]) * window
    assert close(win["bufor_kwh_na_dobe"], expected_buffer, 0.05)             # 104,7 kWh na dobę


# ---------------------------------------------------------------- 4. niezmienniki

def run_all(p):
    """Wszystkie scenariusze × tryby (dla ctl każdy wariant trybu bezpiecznego), ze śladem kroków."""
    for name, sc in g.all_scenarios(p).items():
        for mode in g.MODES:
            for safe_mode in (list(p["tryby_bezpieczne"]) if mode == "ctl" else [None]):
                trace = []
                r = g.simulate(mode, sc, p, safe_mode=safe_mode, trace=trace)
                yield (name, mode, safe_mode), r, trace


def test_step_invariants():
    dt, need, lim = P["stanowisko"]["krok_symulacji_h"], Z["potrzeba_kwh_na_autobus"], Z["limit_przylacza_kw"]
    for key, r, trace in run_all(P):
        energy = [0.0] * Z["autobusy"]
        for row in trace:
            assert all(0.0 <= x <= Z["maks_na_wyjscie_kw"] + 1e-9 for x in row["moc_kw"]), key
            assert all(present or x == 0.0 for present, x in zip(row["obecne"], row["moc_kw"])), key
            assert close(row["pobor_kw"], row["budynek_kw"] + sum(row["moc_kw"]), 1e-9), key
            if row["wylaczenie"]:
                assert row is trace[-1] and r.trip, key           # wyłączenie kończy ładowanie
            else:
                assert row["pobor_kw"] <= lim + 1e-6, key
                energy = [e + x * dt for e, x in zip(energy, row["moc_kw"])]
        assert all(close(e, x, 0.051) for e, x in zip(energy, r.energy_kwh)), key   # bilans energii
        assert all(e <= need + 1e-6 for e in energy), key                          # nikt ponad potrzebę
        assert r.peak_kw == round(max(row["pobor_kw"] for row in trace), 2), key


def test_controller_holds_setpoint():
    winter_need = math.ceil(g.need_kwh(P, winter=True))
    for p in (P, g.with_changes(P, {"zajezdnia.potrzeba_kwh_na_autobus": winter_need})):
        for name, sc in g.all_scenarios(p).items():
            if sc["czujnik"]:
                r = g.simulate("ctl", sc, p)
                assert not r.trip and r.peak_kw <= C["nastawa_kw"] + 1e-6, name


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


def test_timestep_independence():
    fine = g.with_changes(P, {"stanowisko.krok_symulacji_h": 5 / 60})
    for coarse_t, fine_t in ((g.table(P), g.table(fine)), (g.safe_table(P), g.safe_table(fine))):
        for sc, cols in coarse_t.items():
            for m, a in cols.items():
                b = fine_t[sc][m]
                assert (a["ready"], a["trip"]) == (b["ready"], b["trip"]), (sc, m)
                assert close(a["short_kwh"], b["short_kwh"], 0.5), (sc, m)
    wa, wb = g.week_table(P), g.week_table(fine)
    for season, row in wa.items():
        for v, x in row.items():
            assert close(x, wb[season][v], 0.5), (season, v)


def test_bench_values():
    b, s = g.bench_values(P), P["stanowisko"]
    # „Nastawa 38 kW (0,95 A na stanowisku)”; wyjście 15 kW = 0,375 A; biuro 0,125 A; warsztat 0,375 A
    assert (b["nastawa_a"], b["wyjscie_maks_a"], b["biuro_a"], b["warsztat_a"]) == (0.95, 0.375, 0.125, 0.375)
    assert (b["bez_laptopa_kw_na_wyjscie"], b["bez_laptopa_a_na_wyjscie"]) == (6.0, 0.15)
    # limit sumy wyjść w firmware (ochrona zasilacza) nie obcina sterownika w zwykłej pracy
    assert b["nastawa_a"] - b["biuro_a"] <= s["maks_suma_wyjsc_a"]
    assert s["limit_a"] < s["zasilacz_a"]


def test_params_consistent():
    assert Z["potrzeba_kwh_na_autobus"] == math.ceil(g.need_kwh(P))        # 100 × 1,15 / 0,9 = 127,8
    assert Z["okno_noc_h"] == 24 - W["przyjazd_h"] + W["wyjazd_h"]
    assert Z["okno_noc_i_poludnie_h"] - Z["okno_noc_h"] == W["przerwa_do_h"] - W["przerwa_od_h"]
    assert Z["budynek_bazowy_kw"] < C["nastawa_kw"] < Z["limit_przylacza_kw"]
    s = P["stanowisko"]
    assert close(s["limit_a"] * s["skala_kw_na_amper"], Z["limit_przylacza_kw"], 1e-9)
    assert C["tryb_bezpieczny"] in P["tryby_bezpieczne"]
    for sc in g.all_scenarios(P).values():
        assert sc.get("warsztat_od_h", 0) + Z["skok_warsztatu_h"] <= sc["okno_h"]
