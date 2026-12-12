import json
import re
from html.parser import HTMLParser

import gridlight_sim as g
import planer

P = g.load_params()
REPO = g.PARAMS_PATH.parent.parent
HTML = (REPO / "site" / "index.html").read_text(encoding="utf-8")

NAMES_WITH_DIGITS = ("WFEO Hackathon 2027", "Challenge 2", "SDG 7", "12 V", "3D", "ESP32-C3", "ACS712",
                     "github.com/Kubam999/gridlight-depot",
                     # nazwy w sekcji Sources
                     "tariff for 2026", "Alfen DC Charger 30 kW", "Sungrow 30 kW", "SDM630MCT", "Raspberry Pi 5", "RS485")
SKIPPED_TAGS = ("script", "style", "code", "title")


def _json(path):
    return json.loads((REPO / path).read_text(encoding="utf-8"))


def site_data() -> dict:
    plan_file = _json("data/plan_referencyjny.json")
    return {
        "params": P,
        "plan": plan_file["plan"],
        "survey": plan_file["przebieg_z_ankiet"],
        "expected": _json("data/expected_results.json"),
        "demo": {name: _json(f"data/demo/{name}.json") for name in g.scenarios(P, "scenariusze_demo")},
    }


DATA = site_data()
MISSING = object()


def lookup(path: str):
    node = DATA
    for key in path.split("."):
        if isinstance(node, list) and key.isdigit() and int(key) < len(node):
            node = node[int(key)]
        elif isinstance(node, dict) and key in node:
            node = node[key]
        else:
            return MISSING
    return node


class Page(HTMLParser):

    def __init__(self):
        super().__init__()
        self.elements, self.text, self.open = [], [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        empty_text = attrs.get("data-empty") or next((a["data-empty"] for _, a in reversed(self.open)
                                                       if "data-empty" in a), None)
        self.elements.append((tag, attrs, empty_text))
        if tag not in ("meta", "link", "br", "img", "path", "rect", "line"):
            self.open.append((tag, attrs))

    def handle_endtag(self, tag):
        while self.open and self.open.pop()[0] != tag:
            pass

    def handle_data(self, data):
        if not any(tag in SKIPPED_TAGS for tag, _ in self.open):
            self.text.append(data)


PAGE = Page()
PAGE.feed(HTML)


def test_every_number_on_the_site_comes_from_the_data():
    paths = [(attrs["data-value"], attrs, empty) for _, attrs, empty in PAGE.elements if "data-value" in attrs]
    assert len(paths) > 100
    for path, attrs, empty_text in paths:
        value = lookup(path)
        assert value is not MISSING, f"{path}: nie ma takiej wartości w danych"
        if value is None:
            assert empty_text, f"{path}: null w danych, a element nie ma tekstu data-empty"
        elif isinstance(value, bool):
            assert "data-true" in attrs and "data-false" in attrs, f"{path}: brak data-true / data-false"
        else:
            assert isinstance(value, (int, float, str)), f"{path}: to nie liczba ani tekst"
        if attrs.get("data-format") in ("clock", "minutes", "percent"):
            assert isinstance(value, (int, float)), f"{path}: format {attrs['data-format']} wymaga liczby"
    for _, attrs, _ in PAGE.elements:
        if "data-if-null" in attrs:
            assert lookup(attrs["data-if-null"]) is not MISSING, attrs["data-if-null"]
        if "data-chart-source" in attrs:
            assert "tryby" in lookup(attrs["data-chart-source"]), attrs["data-chart-source"]


def test_charts_use_modes_that_exist():
    source = next(attrs["data-chart-source"] for _, attrs, _ in PAGE.elements if "data-chart-source" in attrs)
    modes = [attrs["data-chart-mode"] for _, attrs, _ in PAGE.elements if "data-chart-mode" in attrs]
    assert modes and set(modes) <= set(lookup(source)["tryby"])


def test_no_hard_coded_numbers_in_the_text():
    text = " ".join(PAGE.text)
    for name in NAMES_WITH_DIGITS:
        text = text.replace(name, "")
    found = re.findall(r"[^.!?]*\d[^.!?]*", text)
    assert not found, f"cyfry wpisane w tekście strony (przenieś do danych i wstaw przez data-value): {found[:3]}"


def test_text_rules():
    assert "—" not in HTML, "strona nie używa myślników typu em dash"
    assert '<html lang="en"' in HTML


def test_sentences_about_results_still_match_the_data():
    buses = P["zajezdnia"]["autobusy"]
    limit = P["zajezdnia"]["limit_przylacza_kw"]
    for name, demo_run in DATA["demo"].items():
        modes = {mode: run["wynik"] for mode, run in demo_run["tryby"].items()}
        assert modes["ctl"]["ready"] == buses and modes["ctl"]["peak_kw"] <= limit, f"Results, hero: {name}"
        assert modes["ctl"]["peak_kw"] <= DATA["demo"]["warsztat"]["tryby"]["ctl"]["wynik"]["peak_kw"], f"Results: {name}"
        assert modes["s67"]["ready"] < buses and modes["s67"]["przekroczenie_h"] == 0, f"Results: {name}"
        assert modes["s10"]["ready"] == buses, f"Results: {name}"
    assert DATA["demo"]["warsztat"]["tryby"]["s10"]["wynik"]["przekroczenie_h"] > 0, "Results: stały podział ponad limitem"
    assert not any(run["wynik"]["trip"] for d in DATA["demo"].values() for run in d["tryby"].values()), \
        "Results: „it is not a trip”"

    plan, survey = DATA["plan"], DATA["survey"]
    assert plan["przylacze"]["przylacze_bez_sterownika_kw"] > plan["przylacze"]["prog_wylaczenia_kw"] > limit, "The problem"
    assert survey[0]["plan"]["sciezki"]["srednio"]["miesci_sie_autobusow"] < buses, "Limits: longer routes"
    assert survey[0]["plan"]["sciezki"]["srednio"]["potrzebne_przylacze_kw"] > limit, "Limits: longer routes"
    assert plan["tylko_noc"]["gotowe"] < buses, "Limits: no midday charging"
    assert plan["zima"]["zima_typowa"]["wystarcza_bateria"] == "kazda", "Limits: winter (typical)"
    assert plan["zima"]["zima_mroz"]["wystarcza_bateria"] == "zadna", "Limits: winter (extreme frost)"
    assert plan["sciezki"]["zima_mroz"]["potrzebne_przylacze_kw"] > limit, "Limits: winter (extreme frost)"
    odd_hour = DATA["expected"]["wyniki"]["warsztat_o_innej_porze"]
    assert odd_hour["zegar"]["peak_kw"] > limit >= odd_hour["ctl"]["peak_kw"], "Limits: a building that follows the clock"
    usual = DATA["expected"]["wyniki"]["skok_w_warsztacie"]
    assert usual["zegar"]["ready"] == buses and usual["zegar"]["przekroczenie_h"] == 0, "Limits: timer schedule"
    safe = DATA["expected"]["tryb_bezpieczny"]["awaria_i_warsztat_o_innej_porze"][P["sterownik"]["tryb_bezpieczny"]]
    assert safe["peak_kw"] > limit, "Limits: safe mode is a guess"
    assert HTML.count('text-anchor="middle">Charger</text>') == buses, "How it works: diagram"
    for season in g.SEASONS:
        assert (plan["koszty"][season]["przylacze_bez_sterownika"]["przyrost_kw"]
                > plan["koszty"][season]["przylacze_ze_sterownikiem"]["przyrost_kw"]), f"What it costs: {season}"
    average = plan["koszty"]["srednio"]
    assert average["sterowanie"]["domyka_dobe"], "What it costs, lead: the controller is all the depot needs"
    assert average["przylacze_ze_sterownikiem"]["przyrost_kw"] == 0, "One minute, Innovation: no extra contracted power"
    assert DATA["demo"]["warsztat"]["tryby"]["s10"]["wynik"]["peak_kw"] > limit, "How it works, what already exists: fixed split"
    assert plan["koszty"]["zima_typowa"]["bufor_ze_sterownikiem"]["bufor_nominalny_kwh"] > 0, "How it works, what already exists: buffer"
    totals = [average[way]["razem_po_dotacji_zl"]["0%"] for way in ("sterowanie", "przylacze_bez_sterownika")]
    assert None in totals or totals[0] * 10 < totals[1], "What it costs, lead: a fraction of a bigger connection"


def test_links_inside_the_page_have_a_target():
    ids = {attrs["id"] for _, attrs, _ in PAGE.elements if "id" in attrs}
    links = {attrs["href"][1:] for tag, attrs, _ in PAGE.elements if tag == "a" and attrs.get("href", "").startswith("#")}
    assert links and links <= ids, f"linki bez celu: {sorted(links - ids)}"


def test_details_are_native_and_labelled():
    assert HTML.count("<details") == HTML.count("<summary>More detail</summary>") + HTML.count("<summary>Sources</summary>")
    assert HTML.count("<summary>More detail</summary>") > 0


def test_site_reads_the_planner_reference_case():
    assert DATA["plan"]["wejscie"] == planer.normalize(P["przypadki"][planer.REFERENCE_CASE], P)
