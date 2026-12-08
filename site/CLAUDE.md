# Strona projektu: zadanie na wygląd

Ten plik czyta Claude Code przy pracy w `site/`. Obowiązuje razem z `../CLAUDE.md`. Szczegóły techniczne strony są w `README.md` obok.

## Kontekst

To strona zgłoszenia GridLight Depot na WFEO Hackathon 2027, wysyłka 11.12.2026. Treść i liczby są gotowe i sprawdzone. Zadanie dotyczy tylko wyglądu: strona ma mieć własny charakter, a nie wyglądać jak szablon wygenerowany przez AI. Ma też mieć trochę życia.

## Cel

- Pierwszy ekran od razu mówi, czym jest projekt, i pokazuje kluczowy wynik.
- Własny, spójny styl: kolory, fonty, rytm sekcji, szczegóły.
- Ruch tylko tam, gdzie coś znaczy, np. wykres rysujący się przy przewijaniu albo pasek mocy, który się wypełnia. Zawsze z obsługą `prefers-reduced-motion`.
- Dobra wersja na telefon (390 px).

Kierunek do wyboru, nie wymóg: nocna zajezdnia, a światło jako dane, tak jak w prezentacji 3D (`../presentation/`). Bursztyn to moc do autobusów, cyjan to limit przyłącza i sterownik, czerwień to przekroczenie. Jeśli użyjesz tych kolorów, trzymaj to samo znaczenie na całej stronie.

## Konkretne punkty

1. W tabelach kosztów wiersze, które nie domykają zadania, mają klasę `fails-task` (dokłada ją `app.js`). Wyszarz je albo oznacz inaczej, żeby najtańszy wiersz nie wyglądał na rekomendację.
2. Ramka z prezentacją 3D w sekcji `#walkthrough` ma dobrze wyglądać na komputerze i na telefonie.
3. Elementy z klasą `todo` (zdjęcie stanowiska, opisy zespołu) zostaną uzupełnione. Zostaw na nie miejsce, nie usuwaj ich.

## Unikaj

Fioletowych i niebiesko-fioletowych gradientów, siatki identycznych kart z ikonkami, emoji, efektu szkła na wszystkim, cieni na każdym elemencie, ilustracji stockowych i ogólników w stylu „Empowering the future”.

## Wolno

- Zmieniać całe `style.css`.
- Zmieniać układ w `index.html`: kontenery, kolejność bloków w sekcji, klasy, elementy dekoracyjne bez liczb.
- Dodać osobny plik na animacje, np. `motion.js`, bez bibliotek albo z jedną biblioteką z cdn.jsdelivr.net z przypiętą wersją.

## Nie wolno

- Zmieniać tekstów i dopisywać nowych zdań z liczbami. Każda liczba pochodzi z danych i może się jeszcze zmienić.
- Usuwać ani zmieniać atrybutów `data-value`, `data-true`, `data-false`, `data-format`, `data-empty`, `data-if-null` i identyfikatorów `id`.
- Edytować `app.js`, `../data/`, `../sim/` i `../presentation/`.
- Używać myślników typu em dash.

## Sprawdzenie przed oddaniem

- W katalogu repo: `python3 -m http.server`, potem `http://localhost:8000/site/`. Przejrzyj stronę przy 1440 px i 390 px: nic nie wychodzi poza ekran, w konsoli nie ma błędów, żadna liczba nie pokazuje `?`.
- `pytest -q` w `../sim/` przechodzi (`test_site.py` pilnuje liczb i tekstów strony).

## Oddanie

Nowa gałąź, np. `feat/strona-design`, i PR do `main` najpóźniej w środę 10.12 do 12:00.
