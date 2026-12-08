#!/usr/bin/env python3
"""
LUKE TRUCK NAV – offline balíček omezení a míst pro kamiony z výřezu OpenStreetMap.

Použití:  python build_osm.py czech-republic-latest.osm.pbf out/cz-osm.sqlite

Výběr dat je stejný jako dotazy na Overpass v aplikaci (OverpassClient.kt), prvky se ukládají
ve stejném JSON tvaru jako odpověď Overpass – aplikace je tak zpracuje tím samým parserem (OsmParser.kt).
Data: © přispěvatelé OpenStreetMap, licence ODbL 1.0.
"""
import json
import os
import re
import sqlite3
import sys
import time

import osmium

SCHEMA = 1

# --- stejné filtry jako OverpassClient.kt ---------------------------------------------------------
HW = re.compile(r"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|service|living_street|road|track|busway|"
                r"(motorway|trunk|primary|secondary|tertiary)_link)$")
WAY_KEYS = ["maxheight", "maxheight:physical", "maxwidth", "maxwidth:physical", "maxlength", "maxlength:hgv",
            "maxweight", "maxweight:hgv", "maxweightrating", "maxweightrating:hgv", "maxaxleload",
            "maxweight:conditional", "maxheight:conditional", "hgv:conditional"]
NODE_KEYS = ["maxheight", "maxheight:physical", "maxweight", "maxwidth"]

# Klíče, které aplikace nepotřebuje (zmenšení balíčku).
DROP = re.compile(r"^(name:|alt_name|old_name|official_name:|source|note|fixme|FIXME|wikidata|wikipedia|created_by|check_date|survey|"
                  r"tiger:|lanes|turn:|destination|parking:|sidewalk|cycleway|surface|smoothness|lit$|width$|layer$|bridge:)")


def keep_tags(tags):
    return {t.k: t.v for t in tags if not DROP.match(t.k)}


def is_restricted_way(tags):
    if not HW.match(tags.get("highway", "")):
        return False
    if any(k in tags for k in WAY_KEYS):
        return True
    return tags.get("hgv") in ("no", "destination", "delivery") or tags.get("hazmat") == "no"


def is_poi(tags):
    a = tags.get("amenity")
    return (a == "fuel" or a == "weighbridge"
            or (a == "parking" and tags.get("hgv") in ("yes", "designated", "only"))
            or tags.get("highway") in ("services", "rest_area")
            or tags.get("shop") in ("truck", "truck_repair"))


def r7(v):
    return round(v, 7)


class Handler(osmium.SimpleHandler):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.restr_nodes = {}  # node id -> el rowid (uzly s omezením – kvůli vazbě na silnice)
        self.n = {"r_way": 0, "r_node": 0, "poi": 0, "noderef": 0}

    def insert(self, layer, osm, bbox, el):
        cur = self.db.execute("INSERT INTO el(layer, osm, minlat, minlon, maxlat, maxlon, json) VALUES (?,?,?,?,?,?,?)",
                              (layer, osm, bbox[0], bbox[1], bbox[2], bbox[3], json.dumps(el, ensure_ascii=False, separators=(",", ":"))))
        return cur.lastrowid

    def node(self, n):
        if not n.tags:
            return
        tags = None
        if any(k in n.tags for k in NODE_KEYS):
            tags = keep_tags(n.tags)
            lat, lon = r7(n.location.lat), r7(n.location.lon)
            rid = self.insert("r", f"node/{n.id}", (lat, lon, lat, lon), {"type": "node", "id": n.id, "lat": lat, "lon": lon, "tags": tags})
            self.restr_nodes[n.id] = rid
            self.n["r_node"] += 1
        if is_poi(n.tags):
            tags = tags or keep_tags(n.tags)
            lat, lon = r7(n.location.lat), r7(n.location.lon)
            self.insert("p", f"node/{n.id}", (lat, lon, lat, lon), {"type": "node", "id": n.id, "lat": lat, "lon": lon, "tags": tags})
            self.n["poi"] += 1

    def way(self, w):
        tags = w.tags
        hw = HW.match(tags.get("highway", "")) is not None
        if hw and self.restr_nodes:
            for nr in w.nodes:
                rid = self.restr_nodes.get(nr.ref)
                if rid is not None:
                    self.db.execute("INSERT INTO wayref(way_id, el) VALUES (?,?)", (w.id, rid))
                    self.n["noderef"] += 1
        restricted = hw and is_restricted_way(tags)
        poi = is_poi(tags)
        if not restricted and not poi:
            return
        try:
            pts = [(r7(nd.location.lat), r7(nd.location.lon)) for nd in w.nodes if nd.location.valid()]
        except osmium.InvalidLocationError:
            return
        if not pts:
            return
        lats = [p[0] for p in pts]; lons = [p[1] for p in pts]
        bbox = (min(lats), min(lons), max(lats), max(lons))
        kept = keep_tags(tags)
        if restricted:
            rid = self.insert("r", f"way/{w.id}", bbox, {"type": "way", "id": w.id, "tags": kept,
                                                          "geometry": [{"lat": a, "lon": b} for a, b in pts]})
            self.db.execute("INSERT INTO wayref(way_id, el) VALUES (?,?)", (w.id, rid))
            self.n["r_way"] += 1
        if poi:
            c = {"lat": r7((bbox[0] + bbox[2]) / 2), "lon": r7((bbox[1] + bbox[3]) / 2)}
            self.insert("p", f"way/{w.id}", bbox, {"type": "way", "id": w.id, "center": c, "tags": kept})
            self.n["poi"] += 1


def main(src, dst):
    t0 = time.time()
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    if os.path.exists(dst):
        os.remove(dst)
    db = sqlite3.connect(dst)
    db.executescript("""
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE el(id INTEGER PRIMARY KEY, layer TEXT NOT NULL, osm TEXT NOT NULL,
                        minlat REAL, minlon REAL, maxlat REAL, maxlon REAL, json TEXT NOT NULL);
        CREATE TABLE wayref(way_id INTEGER NOT NULL, el INTEGER NOT NULL);
    """)
    header = osmium.io.Reader(src, osmium.osm.osm_entity_bits.NOTHING).header()
    osm_ts = header.get("osmosis_replication_timestamp") or ""
    h = Handler(db)
    h.apply_file(src, locations=True, idx="flex_mem")
    db.executescript("""
        CREATE INDEX el_box ON el(layer, minlat, maxlat);
        CREATE INDEX wayref_way ON wayref(way_id);
    """)
    meta = {
        "schema": str(SCHEMA),
        "osm_timestamp": osm_ts,
        "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": os.path.basename(src),
        "license": "© přispěvatelé OpenStreetMap, ODbL 1.0",
    }
    db.executemany("INSERT INTO meta VALUES (?,?)", meta.items())
    db.execute(f"PRAGMA user_version={SCHEMA}")
    db.commit()
    db.execute("VACUUM")
    db.close()
    print(f"hotovo za {time.time() - t0:.0f} s: {h.n}, OSM k {osm_ts}, {os.path.getsize(dst) / 1e6:.1f} MB")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
