# Strona projektu

Statyczna strona zgłoszenia: zwykły HTML, CSS i JS, bez kroku budowania i bez bibliotek.

```bash
python3 -m http.server        # w katalogu repo
# http://localhost:8000/site/
```

Strona czyta dane ścieżkami względnymi (`../data/…`, `../presentation/…`), więc serwer musi startować w katalogu repo. Otwarta z dysku (`file://`) pokaże komunikat o braku danych.

## Podział na pliki

| Plik | Co w nim jest | Kto zmienia |
| --- | --- | --- |
| `index.html` | cała treść po angielsku, semantyczny HTML, schemat SVG | treść |
| `style.css` | cały wygląd; kolory, czcionki i odstępy to zmienne w `:root` | wygląd |
| `app.js` | wczytanie danych, wstawianie liczb, rysowanie wykresów, osadzenie strony 3D | logika |

Wygląd da się zmienić w samym `style.css`. Wykresy i schemat też biorą z niego kolory i rozmiary (klasy `.chart-*` i `.diagram-*`, zmienna `--chart-height`, rozmiar czcionki `.chart-plot`).

## Liczby

W `index.html` nie ma liczb wpisanych na sztywno. Każdą wstawia `app.js` z plików danych:

```html
<span data-value="params.zajezdnia.limit_przylacza_kw"></span>&nbsp;kW
```

Ścieżka zaczyna się od źródła:

| Źródło | Plik |
| --- | --- |
| `params` | `data/params.json` |
| `plan` | `data/plan_referencyjny.json`, klucz `plan` (planer dla zajezdni referencyjnej) |
| `survey` | `data/plan_referencyjny.json`, klucz `przebieg_z_ankiet` (ten sam plan dla przebiegów z ankiet; `survey.0` to dolny koniec zakresu) |
| `demo.<nazwa>` | `data/demo/<nazwa>.json` |
| `expected` | `data/expected_results.json` |

Dalsze części ścieżki to klucze JSON, a liczba oznacza pozycję na liście (`params.ankiety.rozbudowa_przylacza_mies.0`).

Atrybuty obok `data-value`:

| Atrybut | Znaczenie |
| --- | --- |
| `data-format="clock"` | godzina zegara: 19 → 19:00 |
| `data-format="minutes"` | godziny → minuty: 0.25 → 15 |
| `data-format="percent"` | ułamek → procenty: 0.9 → 90 |
| `data-digits="1"` | stała liczba miejsc po przecinku (domyślnie najwyżej dwa) |
| `data-true`, `data-false` | tekst dla wartości logicznej |
| `data-empty="to confirm"` | na elemencie albo jego przodku: tekst, gdy w danych jest `null` (np. kwota bez stawki); element dostaje klasę `is-pending` |
| `data-if-null="ścieżka"` | osobny atrybut: element widać tylko wtedy, gdy wartość to `null` |

Gdy ścieżki nie ma w danych, element pokazuje `?` z klasą `is-missing`, a konsola błąd z listą ścieżek. Po wczytaniu `<html>` ma `data-state="ready"` (albo `incomplete`, `error`).

Nazwy własne z cyfrą (np. „12 V”, „3D”) są na liście `NAMES_WITH_DIGITS` w `sim/test_site.py`.

## Wykresy

Blok `.chart-group` rysuje po jednym wykresie na każdy element z `data-chart-mode` (tryb z pliku demo). `data-chart-source` wskazuje plik demo, a teksty podpisów i podpowiedzi są w atrybutach `data-label-*` i `data-unit`. Wszystkie wykresy grupy mają wspólną skalę osi Y.

## Strona 3D

`<iframe data-src="../presentation/index.html">` ładuje się sam, gdy ten plik istnieje. Dopóki go nie ma, widać tekst zastępczy, a w konsoli przeglądarki jest jedno 404 dla tego pliku.

## Miejsca do uzupełnienia

Wszystkie mają klasę `todo` i tekst „TO FILL IN”: stawki kosztów (znika samo, gdy `data/params.json` dostanie stawki), strona 3D i opisy siedmiu przystanków, zdjęcie stanowiska z podpisem, opisy członków zespołu.

## Testy

`pytest -q` w `sim/` (plik `sim/test_site.py`) sprawdza, że każda ścieżka `data-value` wskazuje wartość w danych, że w tekście nie ma cyfr poza nazwami własnymi ani myślników typu em dash i że zdania o wynikach nadal zgadzają się z danymi. Po zmianie w `data/params.json` albo w `sim/` odtwórz pliki generowane (lista w `README.md` w katalogu repo).
