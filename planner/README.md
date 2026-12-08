# Planer

Strona: wpisujesz pojazdy, przebiegi, godziny postoju i moc przyłącza, dostajesz:

- ile pojazdów jest rano gotowych, ile procent energii dostały i jaki jest zapas;
- wariant zimowy: typowa zima i skrajny mróz, doba i bilans tygodniowy baterii z porównaniem do użytecznej baterii pojazdu;
- porównanie trzech ścieżek z kosztami: sterowanie na obecnym przyłączu, rozbudowa przyłącza, bufor bateryjny, oraz przyłącze bez sterownika; gdy ogranicza moc ładowarki, komunikat zamiast mocy przyłącza;
- gotowe ustawienia sterownika dla tej zajezdni (nastawa, moc awaryjna na ładowarkę, profil OCPP);
- trzy gotowe przypadki: zajezdnia autobusów szkolnych, przewoźnik ciężarówek, zajezdnia przy słabej sieci poza Europą.

Interfejs po angielsku. Cała logika jest w `sim/planer.py` (funkcja `plan`), która woła rdzeń `sim/gridlight_sim.py`. Wersja w JS musi odtwarzać `data/expected_results.json` (klucz `przypadki`).

```bash
cd sim
python planer.py                          # trzy przypadki z data/params.json
python planer.py --przypadek autobusy_szkolne
python planer.py moja_zajezdnia.json      # własne wejście
python planer.py --json                   # zawartość data/plan_referencyjny.json (plik generowany dla strony projektu)
```

```python
import planer
wynik = planer.plan({"pojazdy": 3, "przebieg_km": 100, "zuzycie_kwh_km": 1.15, "moc_przylacza_kw": 40,
                     "budynek_kw": 5, "przyjazd_h": 19, "wyjazd_h": 6})
```

Błędne wejście kończy się `ValueError` z opisem po angielsku, który zaczyna się od nazwy pola (np. `missing fields: pojazdy`, `przebieg_km: must be greater than 0`). Z wiersza poleceń ten sam opis wychodzi jako jedna linia `Error: …` i kod wyjścia 1. Wszystkie teksty, które planer oddaje do interfejsu, są po angielsku: komunikaty błędów, `ostrzezenia` i `powod` w ścieżkach (`charger power too low`).

## Sprawdzanie wejścia

- wejście to słownik; brak pola wymaganego albo pole spoza tabeli to błąd;
- pola liczbowe muszą być liczbami (nie napisem, nie wartością logiczną, nie NaN);
- większe od 0: `przebieg_km`, zużycia, `moc_przylacza_kw` (i większa niż zapas sterownika do limitu, 2 kW), `moc_ladowarki_kw`, `napiecie_v`, `zabezpieczenie_a` (i nie mniejsze niż prąd przy mocy przyłącza);
- od 0 w górę: `budynek_kw`, `warsztat_kw`; `warsztat_h` od 0 do 24 (0 = bez warsztatu);
- `sprawnosc_ladowania` i `glebokosc_rozladowania`: ułamek większy od 0, najwyżej 1;
- `pojazdy`: liczba całkowita od 1; `dni_robocze`: liczba całkowita od 1 do 7;
- `bateria_nominalna_kwh`: liczba większa od 0 albo dwie liczby [najmniejsza, największa];
- godziny (`przyjazd_h`, `wyjazd_h`, `przerwa_od_h`, `przerwa_do_h`, `warsztat_od_h`) od 0 do 24 i razem z `warsztat_h` co 15 min, bo taki jest krok symulacji (19.5 = 19:30).

## Wejście

Wymagane pola są pogrubione. Brakujące pola biorą wartość z zajezdni referencyjnej (`data/params.json`).

| Pole | Jednostka | Znaczenie (etykieta w interfejsie) | Domyślnie |
| --- | --- | --- | --- |
| **pojazdy** | szt. | vehicles | |
| **przebieg_km** | km/dzień | daily distance per vehicle | |
| **zuzycie_kwh_km** | kWh/km | average consumption | |
| zuzycie_zima_typowe_kwh_km | kWh/km | typical winter consumption | jak średnie (klimat bez zimy) |
| zuzycie_zima_kwh_km | kWh/km | extreme frost consumption | jak średnie |
| **moc_przylacza_kw** | kW | contracted connection power | |
| **budynek_kw** | kW | building base load | |
| warsztat_kw | kW | workshop load on top of the building | 0 |
| warsztat_h | h | workshop duration | 2 |
| warsztat_od_h | godzina | workshop start | przyjazd_h |
| **przyjazd_h** | godzina | vehicles back at the depot | |
| **wyjazd_h** | godzina | vehicles leave | |
| przerwa_od_h, przerwa_do_h | godzina | midday break at the depot (obie albo żadna) | brak przerwy |
| dni_robocze | dni | working days a week | 5 |
| moc_ladowarki_kw | kW | charger power | 30 |
| bateria_nominalna_kwh | kWh lub [min, max] | vehicle battery | [260, 350] |
| glebokosc_rozladowania | 0..1 | usable share of the battery | 0,8 |
| sprawnosc_ladowania | 0..1 | grid-to-battery efficiency | 0,9 |
| zabezpieczenie_a | A | main protection rating | najmniejsze typowe ≥ prąd przy mocy przyłącza |
| napiecie_v | V | line voltage | 400 |

Ograniczenie: kursy w ciągu dnia (`wyjazd_h < przerwa_od_h < przerwa_do_h < przyjazd_h`), postój nocny przez północ.

Warsztat może pracować o dowolnej porze, także przez północ albo w czasie kursów. Planer liczy tylko te godziny warsztatu, które pokrywają się z postojem pojazdów, i widzi je tak samo w harmonogramie doby, w zapasie, w trzech ścieżkach i w bilansie tygodnia. Warsztat w czasie kursów nie zabiera ładowaniu nic.

## Wyjście

| Klucz | Co zawiera |
| --- | --- |
| `wejscie` | wejście uzupełnione wartościami domyślnymi |
| `okno_h` | postój: `noc` i `noc_i_poludnie` (h) |
| `rano` | robocza doba ze sterownikiem (warsztat w swoich godzinach): `gotowe` z `pojazdy`, `dostarczono_proc`, `brak_kwh`, `potrzeba_kwh_na_pojazd`, `szczyt_kw`, `przekroczenie_h`, `przekroczenie_kwh`, `wylaczenie`. `gotowe` liczy pojazdy, które odzyskały całą energię zużytą poprzedniego dnia (brakuje mniej niż 0,5 kWh); sterownik dzieli moc po równo, więc przy niedoborze wszystkie pojazdy mają ten sam procent i `gotowe` wynosi 0. Dlatego każde `gotowe` ma obok `dostarczono_proc` i interfejs pokazuje oba razem: pojazd z 95% energii nie zostaje w zajezdni, a to, czy bateria wystarcza na cały tydzień, mówi bilans tygodniowy (dla zimy w kluczu `zima`) |
| `tylko_noc` | to samo bez ładowania w południe |
| `zapas` | `kwh_na_dobe` i `proc_potrzeby` przy średnim zużyciu (ujemny = brakuje) |
| `zima` | `uzyteczna_bateria_kwh` [min, max] i dla `zima_typowa`, `zima_mroz`: `rano`, `bateria_tygodniowa_kwh` (null = tydzień się nie domyka), `wystarcza_bateria` (`kazda`, `tylko_najwieksza`, `zadna`) |
| `bez_sterownika` | `staly_podzial_bezpieczny` (stały podział na najgorszy pobór budynku) i `ladowarki_pelna_moc` (bez żadnego podziału), w formacie `rano` |
| `przylacze` | prąd przy mocy umownej, próg wyłączenia zabezpieczenia, największa moc ładowarki bez sterownika (z warsztatem i bez), przyłącze potrzebne bez sterownika |
| `sciezki` | trzy ścieżki dla `srednio`, `zima_typowa`, `zima_mroz` (format `sim.three_paths`); obok `miesci_sie_autobusow` z `autobusy` stoi `dostarczono_proc`, czyli procent potrzebnej energii, który sterownik dostarcza wszystkim pojazdom na obecnym przyłączu |
| `koszty` | dla każdego sezonu: `sterowanie`, `przylacze_ze_sterownikiem`, `bufor_ze_sterownikiem`, `przylacze_bez_sterownika`; ilości zawsze, kwoty (`naklady_zl`, `oplaty_stale_zl`, `razem_po_dotacji_zl` dla 0/50/85%) według stawek z `data/params.json`, sekcja `koszty` (netto, PLN, ze źródłem każdej stawki); null, gdy stawki brak albo przypadek jest na liście `koszty.przypadki_bez_kwot` (inny kraj, inna taryfa). `oplaty_stale_zl` to różnica opłat stałych między nową a obecną mocą umowną przez `lata_porownania` lat. `zmiana_grupy_taryfowej` (true/false) przy ścieżkach z przyłączem mówi, że nowa moc przekracza próg grupy taryfowej (40 kW), a wtedy wyższa stawka dotyczy całej mocy umownej, nie tylko przyrostu. Planer nie liczy różnicy stawek zmiennych ani opłat za przekroczenie mocy umownej |
| `ustawienia_sterownika` | `nastawa_kw`, `moc_awaryjna_na_ladowarke_kw` i w amperach na fazę, tryb bezpieczny, oczekiwane godziny warsztatu, przetrzymanie odczytu, gotowy `ocpp_tx_default_profile` (ładunek komendy `SetChargingProfile`), `ostrzezenia` |
| `harmonogram` | doba co 15 min: `godzina`, `budynek_kw`, `moc_kw` na pojazd, `pobor_kw` |

Moc awaryjna na ładowarkę = (nastawa − budynek − warsztat) / pojazdy. Tyle ładowarka bierze sama, gdy sterownik przestanie działać, więc zajezdnia nie przekroczy nastawy nawet przy najgorszym poborze budynku.

## Przypadki

`data/params.json`, sekcja `przypadki`, w formacie wejścia planera. Autobusy szkolne to zajezdnia referencyjna. Przewoźnik ciężarówek i zajezdnia poza Europą mają wartości robocze: pola z listy `do_potwierdzenia` podmienimy danymi od przewoźników (dane firm są na Drive zespołu, nie w repozytorium).
