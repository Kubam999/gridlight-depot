# Strona projektu: wygląd

Ten plik czyta Claude Code przy pracy w `site/`, razem z `../CLAUDE.md`. Szczegóły techniczne strony są w `README.md` obok.

## O co chodzi

To strona zgłoszenia GridLight Depot na WFEO Hackathon 2027. Treść i liczby są już gotowe i sprawdzone. Brakuje jej charakteru: teraz wygląda jak typowa strona zrobiona przez AI. Chcemy, żeby miała własny styl i trochę życia, tak żeby sędzia od pierwszego ekranu widział konkretny projekt, a nie szablon.

## Pomysły na start

- Pierwszy ekran, który od razu mówi, czym jest projekt, i pokazuje kluczowy wynik.
- Własne kolory, fonty i rytm sekcji.
- Ruch tam, gdzie coś znaczy, na przykład wykres rysujący się przy przewijaniu albo pasek mocy, który się wypełnia (z obsługą `prefers-reduced-motion`).
- Dobra wersja na telefon.

Jeden możliwy kierunek, zupełnie do wyboru: nocna zajezdnia, w której światło pokazuje dane, tak jak w prezentacji 3D (`../presentation/`). Tam bursztyn to moc do autobusów, cyjan to limit przyłącza i sterownik, a czerwień to przekroczenie. Fajnie, jeśli kolory znaczą na stronie to samo.

Strona robi się „AI-owa” najczęściej przez fioletowe gradienty, siatkę identycznych kart z ikonkami, emoji i efekt szkła na wszystkim. Warto ich unikać.

## Trzy drobiazgi

1. W tabelach kosztów wiersze, które nie domykają zadania, mają już klasę `fails-task`. Dobrze byłoby je wyszarzyć, żeby najtańszy wiersz nie wyglądał na rekomendację.
2. Ramka z prezentacją 3D w sekcji `#walkthrough` powinna dobrze wyglądać też na telefonie.
3. Elementy z klasą `todo` (zdjęcie stanowiska, opisy zespołu) jeszcze uzupełnimy, więc przyda się dla nich miejsce.

## Jak to jest zbudowane

Teksty i układ są w `index.html`, cały wygląd w `style.css`, a liczby wstawia `app.js` z plików w `../data/`. Liczby mogą się jeszcze zmienić, więc dobrze działa takie podejście:

- `style.css` i układ w `index.html` są w pełni do zmiany. Można też dodać własny plik na animacje.
- Teksty i liczby zostawiamy bez zmian, a elementy z atrybutami `data-*` i identyfikatorami `id` na miejscu, bo po nich `app.js` wstawia dane.
- `app.js`, `../data/`, `../sim/` i `../presentation/` najlepiej zostawić. Jeśli coś tam przeszkadza, daj znać, poprawimy.

## Sprawdzenie

W katalogu repo `python3 -m http.server`, potem `http://localhost:8000/site/`. Warto zerknąć na szerokość komputera i telefonu oraz uruchomić `pytest -q` w `../sim/`, bo `test_site.py` pilnuje, żeby liczby na stronie zgadzały się z danymi.

## Oddanie

PR do `main` z nowej gałęzi, na przykład `feat/strona-design`. Zgłoszenie wysyłamy w czwartek 11.12, więc najlepiej, gdyby wersja była gotowa w środę przed południem. Jeśli zabraknie czasu, wystarczy to, co uda się zrobić.
