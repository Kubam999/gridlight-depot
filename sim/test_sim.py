"""Testy rdzenia: wyniki muszą się zgadzać z data/expected_results.json. Uruchom: pytest -q"""
import json
from pathlib import Path

import gridlight_sim as g

EXPECTED = json.loads((Path(__file__).resolve().parent.parent / "data" / "expected_results.json").read_text(encoding="utf-8"))["wyniki"]


def test_table_matches_expected():
    assert g.table() == EXPECTED


def test_controller_never_exceeds_limit():
    p = g.load_params()
    for sc in p["scenariusze"].values():
        r = g.simulate("ctl", sc, p)
        assert not r.trip and r.peak_kw <= p["zajezdnia"]["limit_przylacza_kw"] + 1e-6


def test_allocate_caps_and_splits():
    assert g.allocate(40, 5, [True, True, True], 15) == [35 / 3] * 3
    assert g.allocate(40, 5, [True, True, False], 15) == [15, 15, 0]
    assert g.allocate(40, 45, [True, True, True], 15) == [0, 0, 0]
