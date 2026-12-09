#!/usr/bin/env python3
"""
Offline vyhledávání: obce a osady, ulice, adresy a firmy/místa v ČR → SQLite s fulltextem (FTS4).

Použití:  python build_search.py OB_ADR_csv.zip czech-republic.osm.pbf out/cz-search.sqlite

Zdroje:
  adresy a ulice – RÚIAN, ČÚZK (adresní místa, CSV; licence CC BY 4.0)
  obce, osady, firmy, sklady, místa – OpenStreetMap (ODbL)
Text pro hledání je normalizovaný (malá písmena, bez diakritiky) – aplikace normalizuje dotaz stejně
(OfflineSearch.normalize v Kotlinu).
"""
import csv
import io
import os
import re
import sqlite3
import sys
import time
import unicodedata
import zipfile
from collections import Counter, defaultdict

import osmium
from pyproj import Transformer

SCHEMA = 1
# Druhy záznamů (pořadí = přednost při stejné shodě).
K_CITY, K_PART, K_STREET, K_ADDR, K_POI = 0, 1, 2, 3, 4

_NONWORD = re.compile(r"[^0-9a-z]+")


def normalize(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return _NONWORD.sub(" ", s).strip()


def r6(v):
    return round(v, 6)


# ------------------------------------------------------------------ RÚIAN

def load_ruian(path, db):
    tr = Transformer.from_crs("EPSG:5514", "EPSG:4326", always_xy=True)
    streets = defaultdict(lambda: [0.0, 0.0, 0])  # (obec, část, ulice) -> součet lat, lon, počet
    cell_obec = defaultdict(Counter)              # mřížka 0,02° -> obce (pro popis firem)
    n = 0
    rows = []
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if not name.lower().endswith(".csv"):
                continue
            with z.open(name) as f:
                rd = csv.reader(io.TextIOWrapper(f, encoding="cp1250"), delimiter=";")
                next(rd, None)
                for c in rd:
                    if len(c) < 18 or not c[16] or not c[17]:
                        continue  # adresa bez souřadnic
                    obec, momc, cast, ulice = c[2], c[4], c[8], c[10]
                    typ, cp, co, znak, psc = c[11], c[12], c[13], c[14], c[15]
                    # S-JTSK: Y, X kladně → EPSG:5514 záporně.
                    lon, lat = tr.transform(-float(c[16]), -float(c[17]))
                    lat, lon = r6(lat), r6(lon)
                    cislo = ("č. ev. " if typ.startswith("č.ev") else "") + cp + (f"/{co}{znak}" if co else "")
                    if ulice:
                        label = f"{ulice} {cislo}"
                        streets[(obec, cast, ulice, momc)][0] += lat
                        streets[(obec, cast, ulice, momc)][1] += lon
                        streets[(obec, cast, ulice, momc)][2] += 1
                    else:
                        label = f"{cast} {cislo}"
                    place = cast if cast == obec else f"{cast}, {obec}" if cast else obec
                    if momc and momc not in place:
                        place = f"{momc}, {place}" if not ulice else place
                    psc_f = f"{psc[:3]} {psc[3:]}" if len(psc) == 5 else psc
                    sub = f"{psc_f} {place}".strip()
                    text = normalize(f"{label} {cast} {obec} {momc} {psc}")
                    rows.append((K_ADDR, label, sub, lat, lon, 0, text))
                    cell_obec[(int(lat / 0.02), int(lon / 0.02))][obec] += 1
                    n += 1
                    if len(rows) >= 50_000:
                        insert(db, rows); rows.clear()
    insert(db, rows)
    srows = []
    for (obec, cast, ulice, momc), (la, lo, k) in streets.items():
        place = cast if cast == obec else f"{cast}, {obec}" if cast else obec
        srows.append((K_STREET, ulice, f"Ulice · {place}", r6(la / k), r6(lo / k), k,
                      normalize(f"{ulice} {cast} {obec} {momc}")))
    insert(db, srows)
    print(f"RÚIAN: {n} adres, {len(srows)} ulic")
    return cell_obec


# ------------------------------------------------------------------ OSM

PLACE_KIND = {"city": (K_CITY, "Město", 100000), "town": (K_CITY, "Město", 20000), "village": (K_CITY, "Obec", 1000),
              "hamlet": (K_PART, "Osada", 100), "suburb": (K_PART, "Městská část", 5000),
              "quarter": (K_PART, "Čtvrť", 3000), "neighbourhood": (K_PART, "Čtvrť", 500),
              "isolated_dwelling": (K_PART, "Samota", 10), "locality": (K_PART, "Místo", 5)}

# Popisky druhů míst (to nejdůležitější pro řidiče první).
POI_LABELS = [
    ("amenity", "fuel", "Čerpací stanice"), ("amenity", "parking", "Parkoviště"), ("highway", "services", "Odpočívka"),
    ("highway", "rest_area", "Odpočívka"), ("shop", "truck", "Servis nákladních vozidel"),
    ("shop", "truck_repair", "Servis nákladních vozidel"), ("amenity", "weighbridge", "Váha"),
    ("building", "warehouse", "Sklad"), ("landuse", "industrial", "Průmyslový areál"), ("industrial", None, "Průmysl"),
    # Pojmenované budovy (často jediný záznam firmy v OSM, např. „Cihelna Wienerberger“ z RÚIAN).
    ("building", "industrial", "Průmyslová budova"), ("building", "manufacture", "Výrobní budova"),
    ("building", "commercial", "Komerční budova"), ("building", "retail", "Obchod"), ("building", "office", "Kancelářská budova"),
    ("landuse", "commercial", "Komerční areál"), ("landuse", "retail", "Obchodní areál"),
    ("man_made", "works", "Závod"), ("office", None, "Firma"), ("craft", None, "Řemeslo"), ("shop", "car_repair", "Autoservis"),
    ("shop", "supermarket", "Supermarket"), ("shop", "mall", "Obchodní centrum"), ("shop", None, "Obchod"),
    ("amenity", "restaurant", "Restaurace"), ("amenity", "fast_food", "Rychlé občerstvení"), ("amenity", "cafe", "Kavárna"),
    ("amenity", "pub", "Hospoda"), ("amenity", "bar", "Bar"), ("amenity", "pharmacy", "Lékárna"),
    ("amenity", "hospital", "Nemocnice"), ("amenity", "clinic", "Poliklinika"), ("amenity", "doctors", "Lékař"),
    ("amenity", "dentist", "Zubař"), ("amenity", "veterinary", "Veterina"), ("amenity", "bank", "Banka"),
    ("amenity", "post_office", "Pošta"), ("amenity", "police", "Policie"), ("amenity", "fire_station", "Hasiči"),
    ("amenity", "townhall", "Úřad"), ("amenity", "school", "Škola"), ("amenity", "kindergarten", "Školka"),
    ("amenity", "university", "Vysoká škola"), ("amenity", "college", "Škola"), ("amenity", "library", "Knihovna"),
    ("amenity", "theatre", "Divadlo"), ("amenity", "cinema", "Kino"), ("amenity", "place_of_worship", "Kostel"),
    ("amenity", "marketplace", "Tržiště"), ("amenity", "car_wash", "Myčka"), ("amenity", "charging_station", "Nabíjecí stanice"),
    ("amenity", "vehicle_inspection", "STK"), ("amenity", "bus_station", "Autobusové nádraží"),
    ("amenity", "community_centre", "Kulturní dům"), ("amenity", "car_rental", "Půjčovna aut"),
    ("tourism", "hotel", "Hotel"), ("tourism", "motel", "Motel"), ("tourism", "guest_house", "Penzion"),
    ("tourism", "hostel", "Ubytovna"), ("tourism", "camp_site", "Kemp"), ("tourism", "museum", "Muzeum"),
    ("tourism", "attraction", "Turistický cíl"), ("tourism", "viewpoint", "Vyhlídka"), ("tourism", "zoo", "Zoo"),
    ("historic", "castle", "Hrad / zámek"), ("railway", "station", "Nádraží"), ("aeroway", "aerodrome", "Letiště"),
    ("leisure", "sports_centre", "Sportovní centrum"), ("leisure", "stadium", "Stadion"), ("leisure", "park", "Park"),
    ("leisure", "water_park", "Aquapark"), ("leisure", "swimming_area", "Koupaliště"),
]


def poi_label(tags):
    for k, v, label in POI_LABELS:
        tv = tags.get(k)
        if tv and (v is None or tv == v):
            return label
    return None


class OsmHandler(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.places, self.pois = [], []

    def _add(self, tags, lat, lon):
        name = tags.get("name")
        if not name:
            return
        p = tags.get("place")
        if p in PLACE_KIND:
            kind, label, pop = PLACE_KIND[p]
            try:
                pop = int(tags.get("population") or pop)
            except ValueError:
                pass
            self.places.append((kind, name, label, r6(lat), r6(lon), pop))
            return
        label = poi_label(tags)
        if label:
            brand = tags.get("brand") or tags.get("operator") or ""
            self.pois.append((name, label, brand if brand and brand != name else "", r6(lat), r6(lon)))

    def node(self, n):
        if n.tags and "name" in n.tags:
            self._add(n.tags, n.location.lat, n.location.lon)

    def way(self, w):
        if not w.tags or "name" not in w.tags or "highway" in w.tags and w.tags.get("highway") not in ("services", "rest_area"):
            return
        if "place" not in w.tags and poi_label(w.tags) is None:
            return
        try:
            pts = [(nd.location.lat, nd.location.lon) for nd in w.nodes if nd.location.valid()]
        except osmium.InvalidLocationError:
            return
        if pts:
            self._add(w.tags, (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2,
                      (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2)


    def area(self, a):
        # Jen plochy z relací (multipolygony – velké areály, obchodní centra); uzavřené cesty už řeší way().
        if a.from_way() or not a.tags or "name" not in a.tags:
            return
        if "place" not in a.tags and poi_label(a.tags) is None:
            return
        lats, lons = [], []
        try:
            for ring in a.outer_rings():
                for nd in ring:
                    if nd.location.valid():
                        lats.append(nd.location.lat); lons.append(nd.location.lon)
        except osmium.InvalidLocationError:
            return
        if lats:
            self._add(a.tags, (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2)


def load_osm(path, db, cell_obec):
    h = OsmHandler()
    h.apply_file(path, locations=True, idx="flex_mem")

    def obec_at(lat, lon):
        c = cell_obec.get((int(lat / 0.02), int(lon / 0.02)))
        return c.most_common(1)[0][0] if c else ""

    rows = []
    for kind, name, label, lat, lon, pop in h.places:
        obec = obec_at(lat, lon) if kind == K_PART else ""
        sub = f"{label} · {obec}" if obec and obec != name else label
        rows.append((kind, name, sub, lat, lon, pop, normalize(f"{name} {obec}")))
    for name, label, brand, lat, lon in h.pois:
        obec = obec_at(lat, lon)
        sub = " · ".join(x for x in (label, brand, obec) if x)
        rows.append((K_POI, name, sub, lat, lon, 0, normalize(f"{name} {brand} {label} {obec}")))
    insert(db, rows)
    print(f"OSM: {len(h.places)} obcí a míst, {len(h.pois)} firem a míst")


# ------------------------------------------------------------------ DB

# ID: obce, ulice a firmy dostanou malá čísla, adresy velká – fulltext vrací výsledky podle ID,
# takže při omezeném počtu výsledků mají obce/ulice/firmy přednost před tisíci adres.
_next_id = {K_CITY: 1, K_PART: 1_000_000, K_STREET: 2_000_000, K_POI: 3_000_000, K_ADDR: 50_000_000}


def insert(db, rows):
    if not rows:
        return
    cur = db.cursor()
    for kind, name, sub, lat, lon, rank, text in rows:
        pid = _next_id[kind]; _next_id[kind] += 1
        cur.execute("INSERT INTO place(id, kind, name, sub, lat, lon, rank) VALUES (?,?,?,?,?,?,?)", (pid, kind, name, sub, lat, lon, rank))
        cur.execute("INSERT INTO place_fts(docid, text) VALUES (?,?)", (pid, text))


def main(ruian, pbf, dst):
    t0 = time.time()
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    if os.path.exists(dst):
        os.remove(dst)
    db = sqlite3.connect(dst)
    db.executescript("""
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA page_size=4096;
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE place(id INTEGER PRIMARY KEY, kind INTEGER, name TEXT, sub TEXT, lat REAL, lon REAL, rank INTEGER);
        CREATE VIRTUAL TABLE place_fts USING fts4(content="", text);
    """)
    cell_obec = load_ruian(ruian, db)
    load_osm(pbf, db, cell_obec)
    db.execute("INSERT INTO place_fts(place_fts) VALUES('optimize')")
    # Zpětné hledání (adresa bodu na mapě): jen adresy, podle zeměpisné šířky.
    db.execute("CREATE INDEX place_addr_lat ON place(lat) WHERE kind = 3")
    m = re.search(r"(\d{8})", os.path.basename(ruian))
    meta = {"schema": str(SCHEMA), "ruian": m.group(1) if m else "",
            "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "license": "Adresy © ČÚZK (RÚIAN, CC BY 4.0); místa © přispěvatelé OpenStreetMap (ODbL)"}
    db.executemany("INSERT INTO meta VALUES (?,?)", meta.items())
    db.execute(f"PRAGMA user_version={SCHEMA}")
    db.commit()
    db.execute("VACUUM")
    db.close()
    print(f"hotovo za {time.time() - t0:.0f} s, {os.path.getsize(dst) / 1e6:.1f} MB")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
