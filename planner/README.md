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
```

```python
import planer
wynik = planer.plan({"pojazdy": 3, "przebieg_km": 100, "zuzycie_kwh_km": 1.15, "moc_przylacza_kw": 40,
                     "budynek_kw": 5, "przyjazd_h": 19, "wyjazd_h": 6})
```

Błędne wejście kończy się `ValueError` z opisem (np. „brak pól: pojazdy”).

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

## Wyjście

| Klucz | Co zawiera |
| --- | --- |
| `wejscie` | wejście uzupełnione wartościami domyślnymi |
| `okno_h` | postój: `noc` i `noc_i_poludnie` (h) |
| `rano` | robocza doba ze sterownikiem (warsztat w swoich godzinach): `gotowe` z `pojazdy`, `dostarczono_proc`, `brak_kwh`, `potrzeba_kwh_na_pojazd`, `szczyt_kw`, `przekroczenie_h`, `przekroczenie_kwh`, `wylaczenie` |
| `tylko_noc` | to samo bez ładowania w południe |
| `zapas` | `kwh_na_dobe` i `proc_potrzeby` przy średnim zużyciu (ujemny = brakuje) |
| `zima` | `uzyteczna_bateria_kwh` [min, max] i dla `zima_typowa`, `zima_mroz`: `rano`, `bateria_tygodniowa_kwh` (null = tydzień się nie domyka), `wystarcza_bateria` (`kazda`, `tylko_najwieksza`, `zadna`) |
| `bez_sterownika` | `staly_podzial_bezpieczny` (stały podział na najgorszy pobór budynku) i `ladowarki_pelna_moc` (bez żadnego podziału), w formacie `rano` |
| `przylacze` | prąd przy mocy umownej, próg wyłączenia zabezpieczenia, największa moc ładowarki bez sterownika (z warsztatem i bez), przyłącze potrzebne bez sterownika |
| `sciezki` | trzy ścieżki dla `srednio`, `zima_typowa`, `zima_mroz` (format `sim.three_paths`) |
| `koszty` | dla każdego sezonu: `sterowanie`, `przylacze_ze_sterownikiem`, `bufor_ze_sterownikiem`, `przylacze_bez_sterownika`; ilości zawsze, kwoty (`naklady_zl`, `oplaty_stale_zl`, `razem_po_dotacji_zl` dla 0/50/85%) null, dopóki `data/params.json` nie ma stawek |
| `ustawienia_sterownika` | `nastawa_kw`, `moc_awaryjna_na_ladowarke_kw` i w amperach na fazę, tryb bezpieczny, oczekiwane godziny warsztatu, przetrzymanie odczytu, gotowy `ocpp_tx_default_profile` (ładunek komendy `SetChargingProfile`), `ostrzezenia` |
| `harmonogram` | doba co 15 min: `godzina`, `budynek_kw`, `moc_kw` na pojazd, `pobor_kw` |

Moc awaryjna na ładowarkę = (nastawa − budynek − warsztat) / pojazdy. Tyle ładowarka bierze sama, gdy sterownik przestanie działać, więc zajezdnia nie przekroczy nastawy nawet przy najgorszym poborze budynku.

## Przypadki

`data/params.json`, sekcja `przypadki`, w formacie wejścia planera. Autobusy szkolne to zajezdnia referencyjna. Przewoźnik ciężarówek i zajezdnia poza Europą mają wartości robocze: pola z listy `do_potwierdzenia` podmienimy danymi od przewoźników (dane firm są na Drive zespołu, nie w repozytorium).
