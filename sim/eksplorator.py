import json
import sys

import gridlight_sim as g
import planer

FIELDS = ("gotowe", "dostarczono_proc", "szczyt_kw", "przekroczenie_h")
SEASONS = ("srednio", "zima_typowa")


def axis(spec):
    start, stop, step = spec
    values, v = [], start
    while v <= stop + 1e-9:
        values.append(round(v, 6) if isinstance(v, float) else v)
        v += step
    return values


def cell(case, vehicles, km, kw):
    q = dict(case, pojazdy=vehicles, przebieg_km=km, moc_przylacza_kw=kw)
    q.pop("opis", None)
    q.pop("do_potwierdzenia", None)
    try:
        r = planer.plan(q)
    except ValueError:
        return None
    runs = {"srednio": r["rano"], "zima_typowa": r["zima"]["zima_typowa"]["rano"]}
    out = {season: [runs[season][f] for f in FIELDS] for season in SEASONS}
    full = r["bez_sterownika"]["ladowarki_pelna_moc"]
    out["bez_sterownika"] = [full["szczyt_kw"], full["wylaczenie"], r["przylacze"]["prog_wylaczenia_kw"]]
    return out


def build(P=None):
    P = P or g.load_params()
    spec = P["eksplorator"]
    case = P["przypadki"][spec["przypadek"]]
    axes = {name: axis(spec[name]) for name in ("pojazdy", "przebieg_km", "moc_przylacza_kw")}
    grid = [[[cell(case, n, km, kw) for kw in axes["moc_przylacza_kw"]]
             for km in axes["przebieg_km"]]
            for n in axes["pojazdy"]]
    return {
        "_opis": "PLIK GENEROWANY, nie edytuj ręcznie. Odtwórz: python sim/eksplorator.py > data/eksplorator.json",
        "przypadek": spec["przypadek"],
        "start": {"pojazdy": case["pojazdy"], "przebieg_km": case["przebieg_km"],
                  "moc_przylacza_kw": case["moc_przylacza_kw"]},
        "osie": axes,
        "pola": list(FIELDS),
        "pola_bez_sterownika": ["szczyt_kw", "wylaczenie", "prog_wylaczenia_kw"],
        "wyniki": grid,
    }


def dump(data):
    lines = ["{"]
    head = {k: v for k, v in data.items() if k != "wyniki"}
    for k, v in head.items():
        lines.append(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},")
    lines.append('  "wyniki": [')
    rows = []
    for plane in data["wyniki"]:
        rows.append("    [\n" + ",\n".join("      " + json.dumps(row, separators=(",", ":")) for row in plane) + "\n    ]")
    lines.append(",\n".join(rows))
    lines.append("  ]")
    lines.append("}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.stdout.write(dump(build()))
