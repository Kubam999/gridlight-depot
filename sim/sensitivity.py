"""Analiza wrażliwości: które założenie najbardziej zmienia wynik.

Dla każdej wartości z params["wrazliwosc"] (reszta parametrów bez zmian) liczymy:
- zapas energii na dobę (kWh) przy średnim zużyciu i zimą, okno noc + południe (three_paths),
- potrzebną użyteczną baterię na autobus zimą (kWh) w trzech wariantach przerwy w południe (week_table).
Uruchom: python sim/sensitivity.py          (tabela)
         python sim/sensitivity.py --json   (wiersze w JSON, np. do studium albo planera)
"""
from __future__ import annotations

import json
import sys

import gridlight_sim as g


def variant(p: dict, key: str, value: float) -> dict:
    """Parametry z jedną zmienioną wartością. Godziny kursów zmieniamy razem z oknami postoju;
    warsztat zaczyna się razem z przyjazdem autobusów."""
    z, w = p["zajezdnia"], p["tydzien"]
    if key == "przerwa_h":
        return g.with_changes(p, {"tydzien.przerwa_do_h": w["przerwa_od_h"] + value,
                                  "zajezdnia.okno_noc_i_poludnie_h": z["okno_noc_h"] + value})
    if key == "noc_h":
        delta = value - z["okno_noc_h"]
        changes = {} if w["warsztat_od_h"] is None else {"tydzien.warsztat_od_h": w["warsztat_od_h"] - delta}
        return g.with_changes(p, {**changes, "tydzien.przyjazd_h": w["przyjazd_h"] - delta,
                                  "zajezdnia.okno_noc_h": value,
                                  "zajezdnia.okno_noc_i_poludnie_h": z["okno_noc_i_poludnie_h"] + delta})
    if key == "zajezdnia.limit_przylacza_kw":
        headroom = z["limit_przylacza_kw"] - p["sterownik"]["nastawa_kw"]
        return g.with_changes(p, {key: value, "sterownik.nastawa_kw": value - headroom})
    return g.with_changes(p, {key: value})


def row(key: str, value, q: dict) -> dict:
    out = {
        "parametr": key,
        "wartosc": value,
        "zapas_srednio_kwh_na_dobe": g.three_paths(q, False)["zapas_kwh_na_dobe"],
        "zapas_zima_kwh_na_dobe": g.three_paths(q, True)["zapas_kwh_na_dobe"],
    }
    for name, flags in g.WEEK_VARIANTS.items():
        out[f"bateria_zima_{name}_kwh"] = g.required_battery_kwh(q, True, **flags)
    return out


def sensitivity(p: dict | None = None) -> list[dict]:
    p = p or g.load_params()
    rows = [row("baza", "", p)]
    for key, values in p["wrazliwosc"].items():
        if key.startswith("_"):
            continue
        for value in values:
            rows.append(row(key, value, variant(p, key, value)))
    return rows


def main() -> None:
    rows = sensitivity()
    if "--json" in sys.argv[1:]:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    print(f"{'parametr':34} {'wartość':>8} {'zapas śr.':>10} {'zapas zima':>11}   bateria zima: "
          f"{'codziennie':>10} {'bez piątku':>10} {'bez przerwy':>11}")
    for r in rows:
        bat = [r[f"bateria_zima_{name}_kwh"] for name in g.WEEK_VARIANTS]
        print(f"{r['parametr']:34} {str(r['wartosc']):>8} {r['zapas_srednio_kwh_na_dobe']:10.1f} "
              f"{r['zapas_zima_kwh_na_dobe']:11.1f}                 "
              + " ".join(f"{str(b):>10}" for b in bat))


if __name__ == "__main__":
    main()
