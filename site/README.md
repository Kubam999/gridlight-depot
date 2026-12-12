# Strona projektu

Statyczna strona zgłoszenia: zwykły HTML, CSS i JS, bez kroku budowania i bez bibliotek.

```bash
python3 -m http.server        # w katalogu repo
# http://localhost:8000/site/
```

Strona czyta dane ścieżkami względnymi (`../data/…`, `../presentation/…`), więc serwer musi startować w katalogu repo. Otwarta z dysku (`file://`) pokaże komunikat o braku danych.

`index.html` w katalogu repo tylko przekierowuje na `site/`, więc wystarczy też samo `http://localhost:8000/`. Serwer działa tak długo, jak otwarte jest okno terminala, w którym go uruchomiono. Jeśli przeglądarka pisze, że nie może się połączyć, serwer nie działa: uruchom go jeszcze raz. Gdy port 8000 jest zajęty, użyj innego: `python3 -m http.server 8080`.

## Publikacja na GitHub Pages

Strona potrzebuje katalogów `site/`, `data/` i `presentation/` obok siebie oraz `index.html` z katalogu repo. Wszystkie ścieżki są względne, więc działa pod adresem z podkatalogiem (`https://<konto>.github.io/gridlight-depot/`). Są dwa sposoby; wybierz jeden.

**A. Z gałęzi (najszybciej).** Settings → Pages → Source: *Deploy from a branch* → gałąź (`main` po scaleniu PR albo od razu `feat/strona-design`) → folder `/ (root)` → Save. Po minucie lub dwóch adres pojawia się na tej samej stronie ustawień. Plik `.nojekyll` wyłącza Jekylla. Uwaga: tak publikuje się całe repo, czyli pod adresem strony da się otworzyć także `controller/`, `firmware/`, `sim/` i `docs/`. To w porządku, jeśli repo i tak ma być publiczne.

**B. Przez GitHub Actions (tylko pliki strony).** Settings → Pages → Source: *GitHub Actions*. Workflow `.github/workflows/pages.yml` publikuje wyłącznie `site/`, `data/`, `presentation/`, `LICENSE` i przekierowanie. Uruchamia się po każdym pushu do `main`, który zmienia te pliki, albo ręcznie: Actions → *Publish the project page* → Run workflow. Wymaga, żeby gałąź `feat/strona-design` była już scalona do `main`, bo środowisko `github-pages` domyślnie przyjmuje wdrożenia tylko z gałęzi domyślnej.

Na darmowym koncie GitHub Pages działa tylko dla repo publicznego. Dla repo prywatnego potrzebny jest plan płatny (Pro, Team), a strona i tak jest wtedy publiczna.

Po publikacji sprawdź:

1. Adres główny przekierowuje na `…/site/` i widać liczby (w konsoli `document.documentElement.dataset.state` daje `"ready"`).
2. Scena w hero gra, przyciski scenariuszy działają.
3. Wykresy w sekcji Results są narysowane.
4. Ramka 3D w sekcji 3D walkthrough ładuje model (three.js leży w repo, w `presentation/vendor/three/`).
5. Link „MIT” w stopce otwiera licencję.
6. Na telefonie strona nie przewija się w poziomie.

Stopka nie ma linku do repozytorium, bo repo było prywatne. Gdy stanie się publiczne, link wraca jako akapit `Source code: <a href="https://github.com/Kubam999/gridlight-depot">…</a>` w `<footer>`; nazwa `github.com/Kubam999/gridlight-depot` jest już na liście `NAMES_WITH_DIGITS` w `sim/test_site.py`.

## Podział na pliki

| Plik | Co w nim jest | Kto zmienia |
| --- | --- | --- |
| `index.html` | cała treść po angielsku, semantyczny HTML, schemat SVG | treść |
| `style.css` | cały wygląd; kolory, czcionki i odstępy to zmienne w `:root` | wygląd |
| `app.js` | wczytanie danych, wstawianie liczb, rysowanie wykresów, osadzenie strony 3D | logika |
| `theme.js` | motyw ciemny (domyślny) albo jasny: przycisk w nagłówku, wybór zapamiętany w `localStorage` | wygląd |
| `print` w `style.css` | wersja do druku i PDF (Ctrl+P): jasne tło, bez nawigacji, sceny i ramki 3D | wygląd |
| `explorer.js` | sekcja „Try your depot”: suwaki i wynik z `data/eksplorator.json` (liczy `sim/eksplorator.py`); wyłączenie: `const EXPLORER_ON = false` na górze pliku, wtedy sekcja i link w nawigacji znikają | logika |
| `motion.js` | ruch: pojawianie się bloków przy przewijaniu, bieżąca sekcja w nawigacji, scena zajezdni w hero | wygląd |
| `media.js` | filmy z modelu 3D (`video[data-clip]`): grają tylko wtedy, gdy są na ekranie | wygląd |
| `more.js` | szczegóły w `<details class="more">`: otwiera je, gdy link prowadzi do środka, i na czas druku | logika |
| `img/`, `video/` | rendery modelu 3D, zdjęcie stanowiska, zdjęcia zespołu (`team-*.jpg`, kwadrat 480 px, bez metadanych), dwa filmy bez dźwięku z plakatami | treść |

Wygląd da się zmienić w samym `style.css`. Wykresy i schemat też biorą z niego kolory i rozmiary (klasy `.chart-*` i `.diagram-*`, zmienna `--chart-height`, rozmiar czcionki `.chart-plot`).

Kolory znaczą to samo co w prezentacji 3D: bursztyn (`--amber`) to moc do autobusów, cyjan (`--cyan`) to limit przyłącza i sterownik, czerwień (`--red`) to przekroczenie. Są dwa motywy: ciemny (czarny, domyślny) i jasny (biały). Kolory obu są w `style.css` (`:root` i `:root[data-theme="light"]`), a przełącza je `theme.js`, który zapamiętuje wybór. Żeby bez zapisanego wyboru strona szła za ustawieniem systemu (`prefers-color-scheme`), ustaw `FOLLOW_SYSTEM = true` w `theme.js`. Czcionki Barlow i Barlow Condensed leżą w `site/fonts/` (licencja SIL OFL), bez zewnętrznych serwerów.

## Scena w hero i ruch

`motion.js` nie ma liczb zajezdni. Scena (`<figure class="scene" data-scene>`) wczytuje przebieg z `data/demo/<scenariusz>.json` (atrybuty `data-scene-source` i `data-scene-mode`, przyciski `data-scene-scenario`) i z niego wylicza wszystko, co pokazuje: godzinę, pobór, procent naładowania, jasność ładowarek. Teksty podpisów są w `index.html` w atrybutach `data-text-*` i `data-label-*`; `{kw}` i `{building}` to miejsca na liczby z danych. Gdy pliku demo nie da się wczytać, scena znika, a reszta strony działa.

Klasy `.rv` i `.wipe` (pojawianie się bloków, rysowanie wykresów) dodaje dopiero `motion.js`, więc bez skryptu wszystko jest widoczne. Przy `prefers-reduced-motion` nic się nie rusza: bloki są widoczne od razu, a scena pokazuje koniec postoju.

## Rendery i filmy z modelu 3D

Pod hero jest pas z filmem `video/depot-night.mp4` (`<figure class="film">`) i przyciskiem do sekcji „3D walkthrough”. Rendery ilustrują sekcje: przyłącze w „The problem”, rozdzielnica i film z góry (`video/depot-top.mp4`) w „How it works”, para kadrów ładowarek w „Results”, widok całej zajezdni obok zdjęcia stanowiska w „The 12 V bench”. Każda sekcja z renderem ma raz podpis „Visualisation of the reference depot, assumed layout”.

Rendery są nocne, więc pas i ramki mają stałe ciemne kolory (`--frame`, `--film-*` w `style.css`); w jasnym motywie zdjęcia dostają ciemną ramkę. Przy `prefers-reduced-motion` filmy się nie ładują i widać sam plakat: źródła mają `media="(prefers-reduced-motion: no-preference)"`. W druku filmów nie ma.

`og-image.png` (1200 × 630) to `img/depot-overview.jpg` z tytułem, w czcionkach strony.

## Skrót dla czytającego w kilka minut

Pod pasem z filmem jest blok „The project in one minute” (`#minute`): sześć kafli, po jednym na kryterium oceny WFEO. Kafel ma etykietę kryterium, jedną liczbę z danych (`data-value`), jedno zdanie i link do sekcji.

Każda sekcja zaczyna się zdaniem wniosku (`<p class="lead">`), potem jest krótka część widoczna, a reszta siedzi w natywnym `<details class="more">` z etykietą „More detail”. Nic nie zostało usunięte: tekst tylko zmienił miejsce. `more.js` otwiera `<details>`, gdy link z nawigacji, kafla albo adresu prowadzi do elementu w środku, i na czas druku; w `style.css` druk ma je też otwarte. Zdania wniosku i kafle pilnuje `sim/test_site.py` (wyniki, koszt, brak dodatkowej mocy), razem z tym, że każdy link `#…` ma cel na stronie.

Podrozdział „What already exists, and what we add” (`#existing`, kryterium Innovation) jest widoczny na początku „How it works” jako cztery karty (`.compare`): trzy istniejące drogi i wyróżniona karta z tym, co dodajemy; każda ma jedną liczbę z danych.

Ile tekstu widać bez klikania, liczy się jak słowa tekstu `index.html` poza `<details>` (bez liczb z `data-value` i bez SVG).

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

Stawki kosztów: akapit z klasą `note` i `data-if-null` znika sam, gdy `data/params.json` dostanie stawki, a kwoty do tego czasu pokazują „to confirm”. Tekst zastępczy strony 3D (klasa `todo`) widać tylko wtedy, gdy brakuje `presentation/index.html`.

## Testy

`pytest -q` w `sim/` (plik `sim/test_site.py`) sprawdza, że każda ścieżka `data-value` wskazuje wartość w danych, że w tekście nie ma cyfr poza nazwami własnymi ani myślników typu em dash i że zdania o wynikach nadal zgadzają się z danymi. Po zmianie w `data/params.json` albo w `sim/` odtwórz pliki generowane (lista w `README.md` w katalogu repo).
