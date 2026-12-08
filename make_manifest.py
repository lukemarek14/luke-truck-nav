#!/usr/bin/env python3
"""
Zabalí hotové balíčky (gzip) a zapíše manifest.json, podle kterého aplikace pozná novou verzi.

Použití:  python make_manifest.py out/
Vstup:    out/cz-osm.sqlite (případně další balíčky v PACKAGES)
Výstup:   out/cz-osm.sqlite.gz, out/manifest.json
"""
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time

# id balíčku -> (soubor, popis pro aplikaci)
PACKAGES = {
    "osm": ("cz-osm.sqlite", "Omezení pro kamiony a místa (OSM)"),
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(out):
    pkgs = []
    for pid, (name, title) in PACKAGES.items():
        src = os.path.join(out, name)
        if not os.path.exists(src):
            print(f"přeskakuji {pid}: {src} neexistuje")
            continue
        gz = src + ".gz"
        with open(src, "rb") as fi, gzip.open(gz, "wb", compresslevel=9) as fo:
            shutil.copyfileobj(fi, fo, 1 << 20)
        meta = {}
        if name.endswith(".sqlite"):
            con = sqlite3.connect(src)
            meta = dict(con.execute("SELECT k, v FROM meta").fetchall())
            con.close()
        pkgs.append({
            "id": pid,
            "title": title,
            "file": os.path.basename(gz),
            "size": os.path.getsize(gz),
            "sha256": sha256(gz),
            "unpacked": name,
            "unpackedSize": os.path.getsize(src),
            "schema": int(meta.get("schema", 1)),
            "version": meta.get("osm_timestamp") or meta.get("built", ""),
        })
    manifest = {
        "format": 1,
        "region": "CZ",
        "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "attribution": "© přispěvatelé OpenStreetMap (ODbL)",
        "packages": pkgs,
    }
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
