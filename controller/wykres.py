"""Wykres model kontra pomiar z logu CSV sterownika, z jedną liczbą błędu.

Pomiar: i_a (czujnik A, średnia 100 ms). Model: model_a, czyli to, co przewiduje model stanowiska:
biuro (+ warsztat, gdy włączony) z data/params.json, gdy wyłącznik główny jest włączony, plus
kalibracja_k × duty_k z raportu ESP32. Błąd: średni błąd bezwzględny (MAE) w A i w kW zajezdni
(skala z params.json). Wiersze z niewiarygodnym odczytem czujnika A (ok = 0) pomijamy.

Bez dodatkowych bibliotek: wykres to plik SVG (otwiera go każda przeglądarka).
Uruchom: python controller/wykres.py logs/sterownik_<data>.csv      (zapisze obok plik .svg)
"""
from __future__ import annotations

import argparse
import csv
import sys
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sim"))
import gridlight_sim as g  # noqa: E402

STATE_COLORS = {"safe": "#f2c14e", "hold": "#f7e3a1", "fw_fallback": "#f4a259", "tripped": "#e5383b"}


def read_log(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def usable(rows: list[dict]) -> list[tuple[float, float, float]]:
    """(czas, pomiar, model) z wierszy z poprawnym odczytem czujnika A."""
    out = []
    for r in rows:
        if r.get("ok") != "1" or r.get("i_a") in ("", None) or r.get("model_a") in ("", None):
            continue
        out.append((float(r["czas_s"]), float(r["i_a"]), float(r["model_a"])))
    return out


def analyse(rows: list[dict], p: dict) -> dict:
    pts = usable(rows)
    scale = p["stanowisko"]["skala_kw_na_amper"]
    if not pts:
        return {"n": 0, "mae_a": None, "mae_kw": None, "max_a": None}
    errs = [abs(i - m) for _, i, m in pts]
    mae = sum(errs) / len(errs)
    return {"n": len(pts), "mae_a": mae, "mae_kw": mae * scale, "max_a": max(errs),
            "bias_a": sum(i - m for _, i, m in pts) / len(pts)}


def svg(rows: list[dict], result: dict, p: dict, title: str) -> str:
    s, bench = p["stanowisko"], g.bench_values(p)
    scale = s["skala_kw_na_amper"]
    w, h, left, right, top, bottom = 960, 420, 60, 70, 50, 50
    pw, ph = w - left - right, h - top - bottom
    times = [float(r["czas_s"]) for r in rows] or [0.0, 1.0]
    t0, t1 = min(times), max(times) if max(times) > min(times) else min(times) + 1
    y0, y1 = 0.0, max(s["zasilacz_a"], 0.1)

    def x(t):
        return left + (t - t0) / (t1 - t0) * pw

    def y(a):
        a = min(max(a, y0), y1)
        return top + (1 - (a - y0) / (y1 - y0)) * ph

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
             f'font-family="Helvetica, Arial, sans-serif" font-size="12">',
             f'<rect width="{w}" height="{h}" fill="#ffffff"/>']
    # tła stanów (safe, fw_fallback, tripped): jeden prostokąt na każdy ciągły odcinek
    spans, cur = [], None
    for r in rows:
        st = r.get("stan") if r.get("stan") in STATE_COLORS else (
            r.get("stan_sterownika") if r.get("stan_sterownika") in STATE_COLORS else None)
        t = float(r["czas_s"])
        if cur and cur[0] == st:
            cur[2] = t
        else:
            if cur and cur[0]:
                spans.append(cur)
            cur = [st, t, t]
    if cur and cur[0]:
        spans.append(cur)
    for st, ta, tb in spans:
        parts.append(f'<rect x="{x(ta):.1f}" y="{top}" width="{max(x(tb) - x(ta), 1):.1f}" height="{ph}" '
                     f'fill="{STATE_COLORS[st]}" opacity="0.35"/>')
        parts.append(f'<text x="{x(ta) + 3:.1f}" y="{top + 14}" fill="#555">{st}</text>')
    # siatka i osie
    step = 0.25
    a = 0.0
    while a <= y1 + 1e-9:
        parts.append(f'<line x1="{left}" x2="{left + pw}" y1="{y(a):.1f}" y2="{y(a):.1f}" stroke="#e5e5e5"/>')
        parts.append(f'<text x="{left - 8}" y="{y(a) + 4:.1f}" text-anchor="end">{a:.2f}</text>')
        parts.append(f'<text x="{left + pw + 8}" y="{y(a) + 4:.1f}">{a * scale:.0f}</text>')
        a += step
    parts.append(f'<text x="{left - 8}" y="{top - 12}" text-anchor="end">A</text>')
    parts.append(f'<text x="{left + pw + 8}" y="{top - 12}">kW</text>')
    for label, val, color, dy in (("limit", s["limit_a"], "#e5383b", -4),
                                  ("setpoint", bench["nastawa_a"], "#6c757d", 13)):
        parts.append(f'<line x1="{left}" x2="{left + pw}" y1="{y(val):.1f}" y2="{y(val):.1f}" stroke="{color}" '
                     f'stroke-dasharray="6 4"/>')
        parts.append(f'<text x="{left + 6}" y="{y(val) + dy:.1f}" fill="{color}">{label} {val:.2f} A</text>')
    span = t1 - t0
    tick = next(v for v in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800) if span / v <= 12)
    tt = (int(t0 / tick) + 1) * tick
    while tt <= t1:
        parts.append(f'<text x="{x(tt):.1f}" y="{top + ph + 18}" text-anchor="middle">{tt:g}</text>')
        tt += tick
    parts.append(f'<text x="{left + pw / 2}" y="{h - 10}" text-anchor="middle">time [s]</text>')

    def poly(points, color, dash=""):
        if len(points) < 2:
            return ""
        d = " ".join(f"{x(t):.1f},{y(v):.1f}" for t, v in points)
        extra = f' stroke-dasharray="{dash}"' if dash else ""
        return f'<polyline points="{d}" fill="none" stroke="{color}" stroke-width="1.8"{extra}/>'

    # odcinki bez przerw: wiersze z niewiarygodnym odczytem czujnika A rozcinają linię
    segments, seg = [], []
    for r in rows:
        pt = usable([r])
        if pt:
            seg.append(pt[0])
        elif seg:
            segments.append(seg)
            seg = []
    if seg:
        segments.append(seg)
    for seg in segments:
        parts.append(poly([(t, m) for t, _, m in seg], "#f4a259", "5 3"))
        parts.append(poly([(t, i) for t, i, _ in seg], "#1d4e89"))
    if result["n"]:
        head = (f'{escape(title)}: measured vs model, MAE {result["mae_a"]:.3f} A '
                f'= {result["mae_kw"]:.2f} kW depot scale (n = {result["n"]})')
    else:
        head = f"{escape(title)}: no rows with a valid sensor A reading"
    parts.append(f'<text x="{left}" y="22" font-size="15" font-weight="bold">{head}</text>')
    lx = left + pw - 260
    parts.append(f'<line x1="{lx}" x2="{lx + 24}" y1="38" y2="38" stroke="#1d4e89" stroke-width="2"/>'
                 f'<text x="{lx + 30}" y="42">measured (sensor A)</text>')
    parts.append(f'<line x1="{lx + 160}" x2="{lx + 184}" y1="38" y2="38" stroke="#f4a259" stroke-width="2" '
                 f'stroke-dasharray="5 3"/><text x="{lx + 190}" y="42">model</text>')
    parts.append("</svg>")
    return "\n".join(x for x in parts if x)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Measured vs model plot from a controller CSV log.")
    ap.add_argument("log", type=Path, help="CSV log from controller/sterownik.py")
    ap.add_argument("--out", type=Path, help="SVG file to write (default: next to the log)")
    args = ap.parse_args(argv)
    p = g.load_params()
    rows = read_log(args.log)
    result = analyse(rows, p)
    out = args.out or args.log.with_suffix(".svg")
    out.write_text(svg(rows, result, p, args.log.stem), encoding="utf-8")
    if result["n"]:
        print(f"{result['n']} rows: MAE {result['mae_a']:.4f} A = {result['mae_kw']:.2f} kW at depot scale, "
              f"max {result['max_a']:.3f} A, bias {result['bias_a']:+.4f} A")
    else:
        print("no rows with a valid sensor A reading")
    print(f"plot: {out}")


if __name__ == "__main__":
    main()
