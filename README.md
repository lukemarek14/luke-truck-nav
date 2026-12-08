# luke-truck-nav – offline data ČR pro LUKE TRUCK NAV

Repozitář obsahuje jen skripty. Data se každé pondělí automaticky sestaví v GitHub Actions
z aktuálního výřezu OpenStreetMap (Geofabrik) a zveřejní se jako **Release**. Aplikace si je
stahuje z adresy:

```
https://github.com/lukemarek14/luke-truck-nav/releases/latest/download/manifest.json
```

## Balíčky

| Soubor | Obsah |
|---|---|
| `manifest.json` | seznam balíčků, velikosti, SHA-256, verze dat |
| `cz-osm.sqlite.gz` | omezení pro kamiony (výška, šířka, délka, hmotnost, náprava, zákazy) a místa (nafta, parkování, odpočívky, servisy, váhy) |

Připravují se: mapa ČR (PMTiles), vyhledávání adres (RÚIAN), offline trasy (Valhalla).

## Ruční spuštění

V záložce **Actions → Offline data ČR → Run workflow**.

Lokálně (Windows/Linux, Python 3.10+):

```
pip install osmium
python build_osm.py czech-republic-latest.osm.pbf out/cz-osm.sqlite
python make_manifest.py out
```

## Licence dat

Data © přispěvatelé OpenStreetMap, licence [ODbL 1.0](https://opendatacommons.org/licenses/odbl/).
Odvozená databáze je šířena pod stejnou licencí.
