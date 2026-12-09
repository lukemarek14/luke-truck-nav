#!/usr/bin/env python3
"""
Noční mapa z denní (Liberty): stejné detaily (budovy, ikony, popisky), jen přebarvené do tmavé.

Barvy se mění podle role ve stylu:
  plochy (pozadí, voda, les, budovy)  → tmavé, zachovaný odstín
  čáry (silnice, hranice)             → světlejší než podklad, aby silnice vynikly
  text                                → světlý, obrys (halo) tmavý
Použití jako modul: night_style.make_night(style_dict) -> style_dict
"""
import colorsys
import copy
import re

_NAMED = {"white": (255, 255, 255, 1.0), "black": (0, 0, 0, 1.0), "transparent": (0, 0, 0, 0.0)}
_HEX = re.compile(r"^#([0-9a-fA-F]{3,8})$")
_FUNC = re.compile(r"^(rgba?|hsla?)\(\s*([^)]*)\)$")


def parse(c):
    if not isinstance(c, str):
        return None
    s = c.strip().lower()
    if s in _NAMED:
        return _NAMED[s]
    m = _HEX.match(s)
    if m:
        h = m.group(1)
        if len(h) in (3, 4):
            h = "".join(ch * 2 for ch in h)
        if len(h) not in (6, 8):
            return None
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
        return r, g, b, a
    m = _FUNC.match(s)
    if m:
        kind, parts = m.group(1), [p.strip() for p in m.group(2).split(",")]
        try:
            if kind.startswith("rgb"):
                r, g, b = (float(p) for p in parts[:3])
                a = float(parts[3]) if len(parts) > 3 else 1.0
                return int(r), int(g), int(b), a
            h = float(parts[0]) / 360
            sat = float(parts[1].rstrip("%")) / 100
            lig = float(parts[2].rstrip("%")) / 100
            a = float(parts[3]) if len(parts) > 3 else 1.0
            r, g, b = colorsys.hls_to_rgb(h, lig, sat)
            return int(r * 255), int(g * 255), int(b * 255), a
        except (ValueError, IndexError):
            return None
    return None


def fmt(r, g, b, a):
    return f"rgba({int(round(r))},{int(round(g))},{int(round(b))},{round(a, 3)})"


def transform(rgba, role):
    r, g, b, a = rgba
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    if role == "fill":
        # Světlé plochy → tmavé; zachovat odstín (voda modrá, les zelený), ztlumit sytost.
        # Lineárně: rozdíly mezi plochami (budovy × podklad × park) zůstanou čitelné.
        l = 0.085 + 0.45 * (1 - l)
        chroma = (max(r, g, b) - min(r, g, b)) / 255
        if chroma < 0.10:
            # Šedé/béžové plochy → neutrálně modrošedé (ne hnědé).
            h, s = 0.6, 0.14
        else:
            s = s * 0.45
    elif role == "line":
        # Silnice: světlejší než podklad, barevné (dálnice, silnice I. tř.) si drží odstín.
        l = 0.20 + 0.28 * l
        s = s * 0.75
    elif role == "text":
        l = min(0.93, 0.98 - 0.75 * l)
        s = s * 0.6
    elif role == "halo":
        l = 0.06 + 0.06 * (1 - l)
        s = s * 0.4
    r2, g2, b2 = colorsys.hls_to_rgb(h, max(0, min(1, l)), max(0, min(1, s)))
    return fmt(r2 * 255, g2 * 255, b2 * 255, a)


def role_of(prop):
    if "halo" in prop:
        return "halo"
    if prop.startswith("text-"):
        return "text"
    if prop.startswith(("line-", "icon-", "circle-stroke")):
        return "line"
    return "fill"  # background, fill, fill-extrusion, circle…


def recolor(value, role):
    if isinstance(value, list):
        return [recolor(v, role) for v in value]
    if isinstance(value, dict):
        return {k: recolor(v, role) for k, v in value.items()}
    c = parse(value)
    return transform(c, role) if c is not None else value


def make_night(style):
    s = copy.deepcopy(style)
    for layer in s["layers"]:
        paint = layer.get("paint")
        if not paint:
            continue
        for prop in list(paint):
            if "color" in prop:
                paint[prop] = recolor(paint[prop], role_of(prop))
        # 3D budovy v noci méně výrazné.
        if layer.get("type") == "fill-extrusion" and "fill-extrusion-opacity" in paint:
            paint["fill-extrusion-opacity"] = 0.6
    s["name"] = s.get("name", "") + " (noc)"
    return s
