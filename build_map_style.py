#!/usr/bin/env python3
"""
Offline styly mapy (den/noc) + písma + ikony pro balíček mapy ČR.

Použití:  python build_map_style.py out/map-style
Výstup:   out/map-style/{styles/day.json, styles/night.json, fonts/…, sprites/…}

Styly vycházejí z OpenFreeMap (liberty = den, dark = noc; schéma OpenMapTiles), dlaždice místo
z internetu čtou ze souboru cz-map.pmtiles v telefonu. Aplikace při načtení nahradí {LTN_DIR}
skutečnou cestou ke staženým datům.
"""
import json
import os
import re
import sys
import time
import urllib.request

UA = {"User-Agent": "LukeTruckNav-databuild (weekly offline package build)"}
STYLES = {"day": "https://tiles.openfreemap.org/styles/liberty", "night": "https://tiles.openfreemap.org/styles/dark"}
# Rozsahy znaků pro češtinu a okolní jazyky: Latin, Latin Extended A/B, IPA…, Latin Extended Additional, interpunkce.
GLYPH_RANGES = [(s, s + 255) for s in range(0, 8448, 256)]
PLACEHOLDER = "{LTN_DIR}"


def get(url, binary=False):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                data = r.read()
                return data if binary else data.decode("utf-8")
        except Exception as e:  # noqa: BLE001
            if attempt == 3:
                raise RuntimeError(f"{url}: {e}")
            time.sleep(2 + attempt * 3)


def font_dir(name):
    """„Noto Sans Regular“ → „Noto-Sans-Regular“ (bez mezer – bezpečné v adrese souboru)."""
    return re.sub(r"\s+", "-", name.strip())


def rename_fonts(node, mapping):
    if isinstance(node, list):
        return [rename_fonts(x, mapping) for x in node]
    if isinstance(node, dict):
        return {k: rename_fonts(v, mapping) for k, v in node.items()}
    if isinstance(node, str) and node in mapping:
        return mapping[node]
    return node


def fonts_in(style):
    out = set()

    def walk(n):
        if isinstance(n, list):
            for x in n:
                walk(x)
        elif isinstance(n, str) and n.startswith("Noto"):
            out.add(n)

    for layer in style["layers"]:
        walk(layer.get("layout", {}).get("text-font"))
    return out


def main(out):
    os.makedirs(os.path.join(out, "styles"), exist_ok=True)
    fonts, sprites = set(), set()
    styles = {}
    for key, url in STYLES.items():
        s = json.loads(get(url))
        fonts |= fonts_in(s)
        sprites.add(s["sprite"])
        styles[key] = s

    mapping = {f: font_dir(f) for f in fonts}
    for key, s in styles.items():
        sprite_name = s["sprite"].rstrip("/").split("/")[-1]
        sprite_dir = s["sprite"].rstrip("/").split("/")[-2]
        # Rastrový stínovaný reliéf (jen malé zoomy, z internetu) offline vynecháme.
        raster = {k for k, v in s["sources"].items() if v.get("type") == "raster"}
        s["layers"] = [l for l in s["layers"] if l.get("source") not in raster]
        for k in raster:
            del s["sources"][k]
        s["sources"]["openmaptiles"] = {
            "type": "vector",
            "url": f"pmtiles://{PLACEHOLDER}/cz-map.pmtiles",
            "attribution": "© OpenMapTiles © přispěvatelé OpenStreetMap",
        }
        s["glyphs"] = f"{PLACEHOLDER}/fonts/{{fontstack}}/{{range}}.pbf"
        s["sprite"] = f"{PLACEHOLDER}/sprites/{sprite_dir}/{sprite_name}"
        s["layers"] = rename_fonts(s["layers"], mapping)
        s["name"] = f"LUKE TRUCK NAV offline ({key})"
        with open(os.path.join(out, "styles", f"{key}.json"), "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, separators=(",", ":"))

    n = 0
    for f in sorted(fonts):
        d = os.path.join(out, "fonts", mapping[f])
        os.makedirs(d, exist_ok=True)
        for a, b in GLYPH_RANGES:
            data = get(f"https://tiles.openfreemap.org/fonts/{urllib.request.quote(f)}/{a}-{b}.pbf", binary=True)
            with open(os.path.join(d, f"{a}-{b}.pbf"), "wb") as fo:
                fo.write(data)
            n += 1

    for sp in sorted(sprites):
        sprite_name = sp.rstrip("/").split("/")[-1]
        sprite_dir = sp.rstrip("/").split("/")[-2]
        d = os.path.join(out, "sprites", sprite_dir)
        os.makedirs(d, exist_ok=True)
        for suffix in (".json", ".png", "@2x.json", "@2x.png"):
            with open(os.path.join(d, sprite_name + suffix), "wb") as fo:
                fo.write(get(sp + suffix, binary=True))

    print(f"styly: {list(styles)}, písma: {sorted(mapping.values())} ({n} souborů), ikony: {sorted(sprites)}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
