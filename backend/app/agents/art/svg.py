"""Validation for agent-drawn SVG.

Godot crashes on malformed SVG, so nothing reaches the engine unless it parses here.
The rules also hold every drawing to the art direction: one canvas size, the shared
palette, simple vector shapes only, transparent sprites and full-bleed tiles.
"""

import re
import xml.etree.ElementTree as ET

CANVAS = 64
MAX_BYTES = 10_000
SVG_NS = "http://www.w3.org/2000/svg"

ALLOWED = {
    "svg", "g", "path", "rect", "circle", "ellipse", "polygon", "polyline", "line",
    "defs", "linearGradient", "radialGradient", "stop",
}
SHAPES = {"path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}
COLOR_ATTRS = ("fill", "stroke", "stop-color")
NEUTRAL = {"none", "transparent", "currentcolor", "inherit"}
MIN_SHAPES = {"tile": 4, "character": 8, "item": 5, "prop": 5}

_HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_URL = re.compile(r"url\(\s*#([\w-]+)\s*\)")


def _local(tag: str) -> str:
    return tag.split("}", 1)[-1]


def normalize_hex(value: str) -> str:
    value = value.lower()
    if len(value) == 4:
        value = "#" + "".join(ch * 2 for ch in value[1:])
    return value


def _number(value: str | None) -> float | None:
    try:
        return float(str(value).replace("px", "").strip())
    except (TypeError, ValueError):
        return None


def _covers_canvas(el: ET.Element) -> bool:
    if _local(el.tag) != "rect":
        return False
    x, y = _number(el.get("x", "0")), _number(el.get("y", "0"))
    w, h = el.get("width", ""), el.get("height", "")
    full = lambda v: v == "100%" or (_number(v) or 0) >= CANVAS  # noqa: E731
    return (x or 0) <= 0 and (y or 0) <= 0 and full(w) and full(h)


def clean(svg: str) -> str:
    """Strip fences/prolog and make sure the root has the SVG namespace and a 64x64 size."""
    svg = svg.strip()
    svg = re.sub(r"^```(?:svg|xml)?\s*|\s*```$", "", svg)
    svg = re.sub(r"<\?xml[^>]*\?>", "", svg).strip()
    match = re.search(r"<svg\b[^>]*>", svg)
    if not match:
        return svg
    head = match.group(0)
    new_head = head
    if "xmlns=" not in head:
        new_head = new_head.replace("<svg", f'<svg xmlns="{SVG_NS}"', 1)
    if not re.search(r"\swidth=", head):
        new_head = new_head.replace("<svg", f'<svg width="{CANVAS}" height="{CANVAS}"', 1)
    return svg.replace(head, new_head, 1)


def luminance(hex_color: str) -> float:
    """Relative luminance 0 (black) to 1 (white)."""
    value = normalize_hex(hex_color)
    channels = [int(value[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


# Ground tiles sit behind everything: their light and dark tones must stay close.
MAX_TILE_SPREAD = 0.18


_COLOR_VALUE = re.compile(r"((?:fill|stroke|stop-color)\s*(?:=\s*[\"']\s*|:\s*))(#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b)")


def _rgb(hex_color: str) -> tuple[int, int, int]:
    value = normalize_hex(hex_color)
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def _hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{max(0, min(255, round(c))):02x}" for c in rgb)


def snap_to_palette(svg: str, palette: list[str]) -> str:
    """Replace every colour with the nearest palette colour (models can't hold a palette exactly)."""
    choices = [_rgb(p) for p in palette]
    if not choices:
        return svg

    def nearest(match: re.Match) -> str:
        r, g, b = _rgb(match.group(2))
        best = min(choices, key=lambda c: (c[0] - r) ** 2 * 0.3 + (c[1] - g) ** 2 * 0.59 + (c[2] - b) ** 2 * 0.11)
        return match.group(1) + _hex(best)

    return _COLOR_VALUE.sub(nearest, svg)


def _base_color(svg: str) -> str | None:
    """The fill of the tile's full-canvas background rect."""
    for rect in re.findall(r"<rect\b[^>]*>", svg):
        if re.search(r"width=[\"']\s*(64|100%)", rect) and re.search(r"height=[\"']\s*(64|100%)", rect):
            fill = re.search(r"fill=[\"']\s*(#[0-9a-fA-F]{3,6})", rect)
            if fill:
                return normalize_hex(fill.group(1))
    return None


def soften_tile(svg: str) -> str:
    """Blend a tile's colours toward its background until it is calm enough to sit behind sprites."""
    base = _base_color(svg)
    colors = [normalize_hex(m.group(2)) for m in _COLOR_VALUE.finditer(svg)]
    if base is None or not colors:
        return svg
    target = MAX_TILE_SPREAD * 0.9
    keep = 1.0
    for _ in range(12):
        blended = [_blend(c, base, keep) for c in colors]
        if max(map(luminance, blended)) - min(map(luminance, blended)) <= target:
            break
        keep *= 0.8
    if keep >= 1.0:
        return svg
    return _COLOR_VALUE.sub(lambda m: m.group(1) + _blend(m.group(2), base, keep), svg)


def _blend(color: str, base: str, keep: float) -> str:
    """`keep` of the colour's difference from the base survives (1 = unchanged, 0 = the base)."""
    c, b = _rgb(color), _rgb(base)
    return _hex(tuple(b[i] + (c[i] - b[i]) * keep for i in range(3)))


def validate(svg: str, kind: str, palette: list[str], ground: list[str] | None = None) -> list[str]:
    """Problems with one drawing; an empty list means it is safe and on-style.

    `ground` = the muted colours tiles are made of; sprites must mostly use other colours
    so they stand out against the ground.
    """
    if len(svg) > MAX_BYTES:
        return [f"the SVG is {len(svg)} characters; keep it under {MAX_BYTES}"]
    if "<!" in svg:
        return ["no DOCTYPE, ENTITY or CDATA sections"]
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as error:
        return [f"not valid XML ({error}); close every tag and quote every attribute"]

    problems: list[str] = []
    if _local(root.tag) != "svg":
        return ["the root element must be <svg>"]
    view_box = " ".join((root.get("viewBox") or "").replace(",", " ").split())
    if view_box != f"0 0 {CANVAS} {CANVAS}":
        problems.append(f'the root must have viewBox="0 0 {CANVAS} {CANVAS}"')

    shapes = 0
    colors: list[str] = []
    defined: set[str] = set()
    referenced: set[str] = set()
    named: set[str] = set()
    elements = list(root.iter())
    for el in elements:
        name = _local(el.tag)
        if name not in ALLOWED:
            problems.append(f"<{name}> is not allowed; use only {', '.join(sorted(ALLOWED))}")
            continue
        if name in SHAPES:
            shapes += 1
        if el.get("id"):
            defined.add(el.get("id"))
        for attr, value in el.attrib.items():
            key = _local(attr).lower()
            if key.startswith("on") or "href" in key:
                problems.append(f"attribute {key} is not allowed")
            values = [value]
            if key == "style":
                values = re.findall(r"(?:fill|stroke|stop-color)\s*:\s*([^;]+)", value)
            elif key not in COLOR_ATTRS:
                continue
            for v in values:
                v = v.strip()
                colors += [normalize_hex(m.group(0)) for m in _HEX.finditer(v)]
                referenced |= set(_URL.findall(v))
                if not _HEX.search(v) and not _URL.search(v) and v.lower() not in NEUTRAL:
                    named.add(v)

    minimum = MIN_SHAPES.get(kind, 5)
    if shapes < minimum:
        problems.append(f"too simple: use at least {minimum} shapes for real detail")
    if shapes > 160:
        problems.append("too many shapes; stay under 160")
    for missing in sorted(referenced - defined):
        problems.append(f"url(#{missing}) points at nothing; define that gradient in <defs>")
    if named:
        problems.append(f"use hex colours from the palette, not {sorted(named)[:4]}")

    allowed = {normalize_hex(p) for p in palette}
    if colors and allowed:
        off = [c for c in colors if c not in allowed]
        if len(off) / len(colors) > 0.25:
            problems.append(
                f"{len(off)} of {len(colors)} colours are off-palette ({sorted(set(off))[:5]}); "
                f"use only {sorted(allowed)}"
            )

    # (Tile contrast is not checked here: soften_tile() fixes it after validation.)
    ground_set = {normalize_hex(g) for g in ground or []}
    if colors and ground_set:
        if kind != "tile":
            standout = [c for c in colors if c not in ground_set]
            if len(standout) / len(colors) < 0.5:
                problems.append(f"this sprite blends into the ground: use mostly colours that are not ground colours {sorted(ground_set)}")

    full_rects = [el for el in elements if _covers_canvas(el) and (el.get("fill") or "").lower() not in NEUTRAL]
    if kind == "tile" and not full_rects:
        problems.append(f"a tile must start with a full-canvas background <rect width='{CANVAS}' height='{CANVAS}'>")
    if kind != "tile" and full_rects:
        problems.append("sprites need a transparent background: remove the full-canvas rect")
    return problems[:8]
