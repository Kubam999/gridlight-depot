import json

import eksplorator
import gridlight_sim as g

P = g.load_params()
FILE = g.PARAMS_PATH.parent / "eksplorator.json"
DATA = json.loads(FILE.read_text(encoding="utf-8"))


def test_axes_follow_params():
    for name in ("pojazdy", "przebieg_km", "moc_przylacza_kw"):
        assert DATA["osie"][name] == eksplorator.axis(P["eksplorator"][name]), name


def test_start_is_the_reference_case_and_on_the_grid():
    case = P["przypadki"][P["eksplorator"]["przypadek"]]
    for name, value in DATA["start"].items():
        assert value == case[name] and value in DATA["osie"][name], name


def test_grid_shape():
    a = DATA["osie"]
    assert len(DATA["wyniki"]) == len(a["pojazdy"])
    for plane in DATA["wyniki"]:
        assert len(plane) == len(a["przebieg_km"])
        for row in plane:
            assert len(row) == len(a["moc_przylacza_kw"])


def test_cells_match_the_planner():
    a = DATA["osie"]
    case = P["przypadki"][DATA["przypadek"]]
    picks = [(0, 0, 0), (len(a["pojazdy"]) - 1, len(a["przebieg_km"]) - 1, len(a["moc_przylacza_kw"]) - 1)]
    picks.append((a["pojazdy"].index(DATA["start"]["pojazdy"]), a["przebieg_km"].index(DATA["start"]["przebieg_km"]),
                  a["moc_przylacza_kw"].index(DATA["start"]["moc_przylacza_kw"])))
    picks += [(i % len(a["pojazdy"]), (i * 5) % len(a["przebieg_km"]), (i * 7) % len(a["moc_przylacza_kw"])) for i in range(1, 9)]
    for i, j, k in picks:
        expected = eksplorator.cell(case, a["pojazdy"][i], a["przebieg_km"][j], a["moc_przylacza_kw"][k])
        assert DATA["wyniki"][i][j][k] == json.loads(json.dumps(expected)), (i, j, k)


def test_reference_cell_matches_the_project_page_story():
    a, s = DATA["osie"], DATA["start"]
    cell = DATA["wyniki"][a["pojazdy"].index(s["pojazdy"])][a["przebieg_km"].index(s["przebieg_km"])][
        a["moc_przylacza_kw"].index(s["moc_przylacza_kw"])]
    ready, _, peak, over = cell["srednio"]
    assert ready == s["pojazdy"] and peak <= s["moc_przylacza_kw"] and over == 0
    full_peak, trips, _ = cell["bez_sterownika"]
    assert full_peak > s["moc_przylacza_kw"] and trips
