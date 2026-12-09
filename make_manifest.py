#!/usr/bin/env python3
"""
Zabalí hotové balíčky (mapa, omezení, vyhledávání, trasy) a zapíše manifest.json, podle kterého aplikace pozná novou verzi.

Použití:  python make_manifest.py out/
Vstup (co existuje, to se zabalí):
  out/cz-osm.sqlite     → cz-osm.sqlite.gz   (gzip)
  out/cz-map.pmtiles    → cz-map.pmtiles     (bez komprese – dlaždice už komprimované jsou)
  out/cz-search.sqlite  → cz-search.sqlite.gz (gzip)
  out/cz-routing.tar    → cz-routing.tar.gz  (gzip; dlaždice Valhalla, v telefonu se čtou přímo z taru)
  out/map-style/        → cz-map-style.zip   (styly, písma, ikony)
Výstup: out/manifest.json
"""
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
import zipfile

# id: (vstup, výstupní soubor, komprese, popis)
PACKAGES = [
    ("osm", "cz-osm.sqlite", "cz-osm.sqlite.gz", "gzip", "Omezení pro kamiony a místa (OSM)"),
    ("map", "cz-map.pmtiles", "cz-map.pmtiles", "none", "Mapa ČR"),
    ("search", "cz-search.sqlite", "cz-search.sqlite.gz", "gzip", "Vyhledávání adres a míst"),
    ("routing", "cz-routing.tar", "cz-routing.tar.gz", "gzip", "Výpočet tras (Valhalla 3.9)"),
    ("mapstyle", "map-style", "cz-map-style.zip", "zip", "Vzhled mapy (písma, ikony)"),
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dir_size(path):
    return sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(path) for f in fs)


def main(out):
    # Verze dat = časové razítko výřezu OSM (všechny balíčky jsou ze stejného výřezu).
    version = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    osm_db = os.path.join(out, "cz-osm.sqlite")
    if os.path.exists(osm_db):
        con = sqlite3.connect(osm_db)
        version = dict(con.execute("SELECT k, v FROM meta").fetchall()).get("osm_timestamp") or version
        con.close()

    pkgs = []
    for pid, src_name, file_name, comp, title in PACKAGES:
        src = os.path.join(out, src_name)
        dst = os.path.join(out, file_name)
        if not os.path.exists(src):
            print(f"přeskakuji {pid}: {src} neexistuje")
            continue
        if comp == "gzip":
            with open(src, "rb") as fi, gzip.open(dst, "wb", compresslevel=6) as fo:
                shutil.copyfileobj(fi, fo, 1 << 20)
            unpacked_size = os.path.getsize(src)
        elif comp == "zip":
            with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
                for root, _, files in os.walk(src):
                    for f in sorted(files):
                        p = os.path.join(root, f)
                        z.write(p, os.path.relpath(p, src).replace(os.sep, "/"))
            unpacked_size = dir_size(src)
        else:
            unpacked_size = os.path.getsize(src)
        pkgs.append({
            "id": pid,
            "title": title,
            "file": file_name,
            "compression": comp,
            "size": os.path.getsize(dst),
            "sha256": sha256(dst),
            "unpacked": src_name,
            "unpackedSize": unpacked_size,
            "schema": 1,
            "version": version,
        })
    manifest = {
        "format": 1,
        "region": "CZ",
        "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "attribution": "© přispěvatelé OpenStreetMap (ODbL), © OpenMapTiles, adresy © ČÚZK (RÚIAN, CC BY 4.0)",
        "packages": pkgs,
    }
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
