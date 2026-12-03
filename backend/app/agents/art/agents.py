"""The art team: an Art Director, artists working in parallel, and a vision critic."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.agents.art import svg as S
from app.agents.code.project import item_id, item_names
from app.agents.runtime import GameBrief

ART_DIRECTOR = "the Art Director"
ART_CRITIC = "the Art Critic"
ARTISTS = {"tile": "the Tile Artist", "character": "the Character Artist", "item": "the Item Artist", "prop": "the Prop Artist"}

HEX = r"^#[0-9a-fA-F]{6}$"


def snake(text: str) -> str:
    return item_id(text)


# ---------- Art Director ----------


class PaletteColor(BaseModel):
    name: str
    hex: str = Field(pattern=HEX, description="#rrggbb")
    role: str = Field(description="what it is used for, e.g. outline, skin, ground, accent")


class TileBrief(BaseModel):
    zone_type: str
    description: str = Field(description="what the ground looks like, 1 sentence")


class PropIdea(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$", description="snake_case")
    name: str
    zone_type: str = Field(description="the zone type it decorates")
    size: float = Field(description="width in tiles, 0.6 to 2.5")
    description: str


class Lighting(BaseModel):
    day_light: str = Field(pattern=HEX, description="tint of the whole scene by day, near white")
    night_light: str = Field(pattern=HEX, description="tint at night, dark and moody but readable")
    light_color: str = Field(pattern=HEX, description="colour of the player's light")


class ArtPlan(BaseModel):
    style_name: str
    style_summary: str = Field(description="2 sentences: the look and feel")
    palette: list[PaletteColor] = Field(min_length=8, max_length=20)
    outline_color: str = Field(pattern=HEX, description="one dark palette colour used for every outline")
    ground_colors: list[str] = Field(
        min_length=3, max_length=6, description="a muted palette colour meant for ground tiles and rarely used on characters"
    )
    rules: list[str] = Field(min_length=3, max_length=6, description="a concrete drawing rule every artist follows")
    ground: str = Field(description="what the open ground between zones looks like")
    tiles: list[TileBrief]
    props: list[PropIdea] = Field(min_length=3, max_length=14)
    lighting: Lighting

    @model_validator(mode="after")
    def _consistent(self) -> "ArtPlan":
        # Repair what code can fix instead of sending the plan back: colours named outside the
        # palette join it, and prop sizes are clamped to what fits on screen.
        hexes = {S.normalize_hex(c.hex) for c in self.palette}
        for extra, role in [(self.outline_color, "outline"), *[(g, "ground") for g in self.ground_colors]]:
            if S.normalize_hex(extra) not in hexes:
                self.palette.append(PaletteColor(name=role.title(), hex=extra, role=role))
                hexes.add(S.normalize_hex(extra))
        for prop in self.props:
            prop.size = min(2.5, max(0.6, prop.size))
        ids = [p.id for p in self.props]
        if len(ids) != len(set(ids)):
            raise ValueError("prop ids must be unique")
        return self


def zone_types(world: dict) -> list[str]:
    return sorted({z["type"] for l in world["world"]["levels"] for z in l["layout"]["zones"]})


def plan_check(world: dict) -> Callable[[ArtPlan], str | None]:
    needed = set(zone_types(world))

    def check(plan: ArtPlan) -> str | None:
        problems = []
        briefed = {t.zone_type for t in plan.tiles}
        if briefed != needed:
            problems.append(f"tiles must cover exactly these zone types: {sorted(needed)}")
        for prop in plan.props:
            if prop.zone_type not in needed:
                problems.append(f"prop {prop.id} decorates '{prop.zone_type}', which isn't one of {sorted(needed)}")
        return "; ".join(problems[:6]) or None

    return check


def direction_prompt(brief: GameBrief, gdd: dict, world: dict, painted: bool = False) -> str:
    chars = world["characters"]
    cast = [{"who": chars["player"]["name"], "looks": chars["player"]["appearance"]}]
    cast += [{"who": e["name"], "looks": e["appearance"]} for e in chars["enemies"]]
    cast += [{"who": n["name"], "looks": n["appearance"]} for n in chars["npcs"]]
    return (
        f"GAME\n{brief.render()}\n\n"
        f"ART DIRECTION FROM THE DESIGN DOCUMENT\n{json.dumps(gdd['sections']['art_audio'], indent=1)}\n\n"
        f"CAST\n{json.dumps(cast, indent=1)}\n\n"
        f"ZONE TYPES IN THE LEVELS: {zone_types(world)}\n\n"
        "YOUR TASK\nSet one visual style for a top-down 2D game "
        + (
            "painted as detailed, realistic digital paintings by an image model (believable materials, light and "
            "wear; think high-end painted game art). In style_summary, describe the rendering, lighting and mood in "
            "words an image model understands. Tiles are natural ground SURFACES seen from above (asphalt, tiled "
            "floor, grass, dirt, water...): subtle, low-contrast variation only, never stripes, markings, signs, "
            "lettering or large patterns. "
            if painted
            else "drawn as clean vector art (simple shapes, flat colours with one shadow and one highlight tone, a dark "
            "outline). "
        )
        + "Choose 8-14 palette colours "
        "that work together. Pick 3-6 of them as ground_colors: muted tones for the ground tiles; the other colours "
        "must be brighter or more saturated so characters and items stand out against the ground. "
        "Describe the tile for every zone type, and 2-4 props per zone type that make the "
        "places feel real (crates, cars, trees, debris...). Lighting: a near-white day tint and a dark but "
        "readable night tint."
    )


# ---------- Assets ----------


@dataclass(frozen=True)
class AssetSpec:
    id: str
    kind: str  # tile | character | item | prop
    name: str
    brief: str
    size: float = 1.0  # props: width in tiles


def asset_specs(world: dict, plan: ArtPlan) -> list[AssetSpec]:
    chars = world["characters"]
    specs = [AssetSpec("tile_ground", "tile", "Ground", plan.ground)]
    specs += [AssetSpec(f"tile_{t.zone_type}", "tile", t.zone_type.replace("_", " ").title(), t.description) for t in plan.tiles]
    player = chars["player"]
    specs.append(AssetSpec("player", "character", player["name"], f"{player['appearance']} {player['description']}"))
    specs += [AssetSpec(f"enemy_{e['id']}", "character", e["name"], f"{e['appearance']} {e['description']}") for e in chars["enemies"]]
    specs += [AssetSpec(f"npc_{n['id']}", "character", n["name"], f"{n['appearance']} {n['role']}") for n in chars["npcs"]]
    specs += [AssetSpec(f"item_{i}", "item", i.replace("_", " ").title(), f"a pickup: {i.replace('_', ' ')}") for i in item_names(world)]
    specs += [AssetSpec(f"prop_{p.id}", "prop", p.name, p.description, p.size) for p in plan.props]
    return specs


def groups(specs: list[AssetSpec]) -> list[list[AssetSpec]]:
    """Generation units: one tile or character per call; items and props in small batches."""
    units: list[list[AssetSpec]] = []
    for spec in specs:
        if spec.kind in ("tile", "character"):
            units.append([spec])
    for kind in ("item", "prop"):
        batch = [s for s in specs if s.kind == kind]
        units += [batch[i : i + 3] for i in range(0, len(batch), 3)]
    return units


class Drawing(BaseModel):
    id: str
    svg: str = Field(description="the complete SVG document as one string")


class DrawingSet(BaseModel):
    drawings: list[Drawing] = Field(min_length=1, max_length=6)


KIND_RULES = {
    "tile": (
        "A GROUND TILE, seen from straight above. It fills the whole canvas and repeats seamlessly in every "
        "direction. Start with <rect width='64' height='64'> in one muted colour (prefer the ground colours), then "
        "add SUBTLE texture in 1-2 tones close to it in brightness: small cracks, pebbles, planks, grass tufts or seams, each mark smaller than 12 "
        "units. No stripes, no big shapes, no outlines, nothing bright: characters must stand out on top of it. "
        "A mark that crosses an edge must continue on the opposite edge."
    ),
    "character": (
        "A CHARACTER in 3/4 front view (seen from the front and a little above, like Stardew Valley or Enter the "
        "Gungeon), turned slightly to the right, standing with feet near the bottom (y 56-60) and head near the top "
        "(y 6-10), centred horizontally. Chibi proportions: a big head (radius about 11) and a compact body. "
        "Transparent background. Make the silhouette and colours unmistakable for who this is, using bright, "
        "saturated non-ground colours. Outline every shape with the outline colour, stroke-width 2. Add one shadow "
        "tone on the lower/left side and one highlight on the upper/right side."
    ),
    "item": (
        "AN ITEM ICON: a pickup in 3/4 view, centred, filling about 60% of the canvas, transparent background, "
        "bold and simple so it reads at 24 px, bright non-ground colours, outlined with stroke-width 2 in the "
        "outline colour."
    ),
    "prop": (
        "A PROP: a decoration in 3/4 front view (seen from the front and a little above), standing on the bottom "
        "of the canvas, filling about 80% of it, transparent background, outlined with stroke-width 2 in the outline "
        "colour, one shadow tone and one highlight tone. It should read as part of the place, a bit less saturated "
        "than the characters."
    ),
}

EXAMPLE = """EXAMPLE of the format (a different game's chibi knight in 3/4 front view):
<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64' width='64' height='64'><rect x='24' y='47' width='7' height='12' rx='2' fill='#3a4760' stroke='#1b1b24' stroke-width='2'/><rect x='34' y='47' width='7' height='12' rx='2' fill='#3a4760' stroke='#1b1b24' stroke-width='2'/><rect x='19' y='29' width='26' height='22' rx='7' fill='#4a5a78' stroke='#1b1b24' stroke-width='2'/><rect x='21' y='41' width='22' height='4' fill='#7a2f2f'/><rect x='12' y='31' width='8' height='14' rx='3' fill='#4a5a78' stroke='#1b1b24' stroke-width='2'/><rect x='44' y='31' width='8' height='14' rx='3' fill='#4a5a78' stroke='#1b1b24' stroke-width='2'/><rect x='50' y='12' width='4' height='26' rx='1' fill='#c9cfd8' stroke='#1b1b24' stroke-width='2'/><circle cx='32' cy='19' r='11' fill='#c9cfd8' stroke='#1b1b24' stroke-width='2'/><rect x='24' y='17' width='16' height='5' rx='2' fill='#1b1b24'/><circle cx='28' cy='19.5' r='1.5' fill='#f4f1e8'/><circle cx='36' cy='19.5' r='1.5' fill='#f4f1e8'/><path d='M24 11 Q32 3 40 11' fill='none' stroke='#8d97a6' stroke-width='3'/></svg>"""

def palette_hexes(plan: ArtPlan) -> list[str]:
    return [S.normalize_hex(c.hex) for c in plan.palette]


def draw_prompt(brief: GameBrief, plan: ArtPlan, unit: list[AssetSpec], feedback: dict[str, list[str]] | None = None) -> str:
    kind = unit[0].kind
    palette = "\n".join(f"- {c.hex} {c.name} ({c.role})" for c in plan.palette)
    rules = "\n".join(f"- {r}" for r in plan.rules)
    wanted = "\n".join(f"- id '{s.id}': {s.name}. {s.brief}" for s in unit)
    text = (
        f"GAME\n{brief.render()}\n\n"
        f"STYLE: {plan.style_name}. {plan.style_summary}\n"
        f"PALETTE (use ONLY these hex colours):\n{palette}\n"
        f"OUTLINE COLOUR: {plan.outline_color}\n"
        f"GROUND COLOURS (muted; meant for tiles, sprites mostly avoid them): {plan.ground_colors}\n"
        f"DRAWING RULES:\n{rules}\n\n"
        f"WHAT TO DRAW\n{KIND_RULES[kind]}\n\n{wanted}\n\n"
        "SVG RULES\n- viewBox='0 0 64 64', width='64' height='64', xmlns='http://www.w3.org/2000/svg'\n"
        "- only these elements: path, rect, circle, ellipse, polygon, polyline, line, g, defs, linearGradient, "
        "radialGradient, stop\n- presentation attributes (fill, stroke, stroke-width), hex colours only, no text, "
        "no images, no CSS classes\n- 8 to 60 shapes; keep each SVG under 6000 characters\n\n"
        f"{EXAMPLE}\n\n"
        f"Return one drawing per id, using exactly these ids: {[s.id for s in unit]}."
    )
    if feedback:
        notes = "\n".join(f"- {asset}: {note}" for asset, notes in feedback.items() for note in notes)
        text += f"\n\nREDRAW\nThe art critic looked at the previous drawings and asked for these changes:\n{notes}"
    return text


def draw_check(unit: list[AssetSpec], plan: ArtPlan) -> Callable[[DrawingSet], str | None]:
    wanted = {s.id: s for s in unit}
    palette = palette_hexes(plan)
    ground = [S.normalize_hex(g) for g in plan.ground_colors]

    def check(result: DrawingSet) -> str | None:
        got = [d.id for d in result.drawings]
        if sorted(got) != sorted(wanted):
            return f"return exactly one drawing for each of {sorted(wanted)}, got {got}"
        problems = []
        for drawing in result.drawings:
            # Code fixes what it can measure: exact palette colours, calm tiles.
            drawing.svg = S.snap_to_palette(S.clean(drawing.svg), palette)
            kind = wanted[drawing.id].kind
            found = S.validate(drawing.svg, kind, palette, ground)
            problems += [f"{drawing.id}: {problem}" for problem in found]
            if not found and kind == "tile":
                drawing.svg = S.soften_tile(drawing.svg)
        return "; ".join(problems[:8]) or None

    return check


# ---------- Painters (an image model paints; these agents write what to paint) ----------

PAINTERS = {"tile": "the Ground Painter", "character": "the Character Painter", "item": "the Item Painter", "prop": "the Prop Painter"}
PAINT_BATCH = 6

# Added by code to every prompt of a kind, so all assets share one camera, framing and background.
FRAMING = {
    "character": "full-body game character sprite, seen from the front and slightly above (3/4 top-down view), "
                 "standing, turned slightly to the right, whole body visible including feet, centred, "
                 "isolated on a plain white background, no ground, no shadow, no text, no letters",
    "prop": "single game prop, seen from the front and slightly above (3/4 top-down view), whole object visible, "
            "centred, isolated on a plain white background, no ground, no shadow, no text, no letters, no logos",
    "item": "single game item icon, seen from slightly above, whole object visible, centred, large in frame, "
            "isolated on a plain white background, no shadow, no text, no letters, no logos",
    "tile": "seamless ground texture seen straight from above, orthographic top-down, flat even neutral daylight, "
            "medium brightness (never dark or night-time), "
            "subtle low-contrast natural variation, muted colours, uniform fine detail across the whole frame, "
            "no perspective, no horizon, no objects, no characters, no shadows, no stripes, no road markings, "
            "no text, no large shapes, tileable",
}


class PaintPrompt(BaseModel):
    id: str
    prompt: str = Field(description="what to paint: the subject only, 1-3 vivid sentences")


class PaintPrompts(BaseModel):
    prompts: list[PaintPrompt] = Field(min_length=1, max_length=PAINT_BATCH)


def paint_groups(specs: list[AssetSpec]) -> list[list[AssetSpec]]:
    """Prompt-writing units: up to PAINT_BATCH assets of one kind (each is still painted on its own)."""
    units: list[list[AssetSpec]] = []
    for kind in ("tile", "character", "item", "prop"):
        batch = [s for s in specs if s.kind == kind]
        units += [batch[i : i + PAINT_BATCH] for i in range(0, len(batch), PAINT_BATCH)]
    return units


def style_line(plan: ArtPlan) -> str:
    return (
        f"{plan.style_name}: {plan.style_summary} Detailed realistic digital painting, high quality game art, "
        "soft light from the top left."
    )


def paint_request(
    brief: GameBrief,
    plan: ArtPlan,
    unit: list[AssetSpec],
    feedback: dict[str, list[str]] | None = None,
    current: dict[str, str] | None = None,
) -> str:
    kind = unit[0].kind
    wanted = "\n".join(f"- id '{s.id}': {s.name}. {s.brief}" for s in unit)
    text = (
        f"GAME\n{brief.render()}\n\nSTYLE: {style_line(plan)}\n"
        f"KEY COLOURS: {', '.join(f'{c.name} {c.hex}' for c in plan.palette[:10])}\n\n"
        "WHAT IS BEING PAINTED\nAn image model paints each asset from your prompt. Code adds the camera and "
        f"framing to every prompt: \"{FRAMING[kind]}\".\n\n{wanted}\n\n"
        "YOUR TASK\nWrite one prompt per id describing ONLY the subject: what it is, shapes, materials, colours, "
        "condition (wear, dirt, damage), distinctive details that make it recognisable at a small size. "
        + (
            "For ground, describe ONLY the surface material and its fine, even detail (grain, small cracks, "
            "pebbles, grass blades, worn spots); nothing standing on it, no stripes, markings, lettering or "
            "large patterns, even if the description below mentions them. Keep it calm: characters must stand out on it. "
            if kind == "tile"
            else "Never ask for words, lettering, signs with text or graffiti text. "
        )
        + "Concrete visual words, no story, no camera or background words. "
        f"Use exactly these ids: {[s.id for s in unit]}."
    )
    ids = {s.id for s in unit}
    if current and ids & set(current):
        text += "\n\nPREVIOUS PROMPTS\n" + "\n".join(f"- {i}: {p}" for i, p in current.items() if i in ids)
    if feedback:
        notes = "\n".join(f"- {asset}: {note}" for asset, notes in feedback.items() if asset in ids for note in notes)
        if notes:
            text += f"\n\nREPAINT\nThe last images had these problems; change the prompts to fix them:\n{notes}"
    return text


def paint_check(unit: list[AssetSpec]) -> Callable[[PaintPrompts], str | None]:
    wanted = sorted(s.id for s in unit)

    def check(result: PaintPrompts) -> str | None:
        got = sorted(p.id for p in result.prompts)
        if got != wanted:
            return f"return exactly one prompt for each of {wanted}, got {got}"
        short = [p.id for p in result.prompts if len(p.prompt) < 25]
        return f"prompts too short for {short}" if short else None

    return check


class SafePrompt(BaseModel):
    prompt: str = Field(description="the rewritten subject description")


def safe_prompt_request(spec: AssetSpec, subject: str) -> str:
    return (
        f"An image model's safety filter wrongly flagged this description of a video game asset ({spec.kind} "
        f"'{spec.name}') as unsafe:\n\"{subject}\"\n\nYOUR TASK\nRewrite it so it is clearly family-friendly "
        "while keeping the same look: no blood, gore, wounds, corpses, injuries, weapons pointed at anyone, nudity, "
        "body or skin descriptions, or violent words. Describe clothing, colours, materials and silhouette instead. "
        "1-3 sentences."
    )


def plain_prompt(spec: AssetSpec) -> str:
    """Last resort when the filter keeps refusing: just what the asset is."""
    what = {"character": "a video game character", "prop": "a video game prop", "item": "a video game item",
            "tile": "a video game ground surface"}[spec.kind]
    return f"{what}: {spec.name}"


def full_prompt(plan: ArtPlan, spec: AssetSpec, subject: str) -> str:
    return f"{subject.strip().rstrip('.')}. {FRAMING[spec.kind]}. Style: {style_line(plan)}"


# ---------- Choosing between painted options ----------


class Pick(BaseModel):
    better: int = Field(ge=1, description="the number of the better option")
    reason: str = Field(description="one short sentence")


def pick_prompt(brief: GameBrief, plan: ArtPlan, spec: AssetSpec, count: int) -> str:
    return (
        f"GAME\n{brief.render()}\n\nSTYLE: {style_line(plan)}\n\n"
        f"The image shows {count} painted options (numbered left to right) for the {spec.kind} '{spec.name}': "
        f"{spec.brief[:300]}\n\nYOUR TASK\nPick the option that best shows this {spec.kind} as described, reads "
        "clearly at small size, shows the whole body in the requested 3/4 top-down view, and fits the style. "
        f"Answer with its number (1-{count})."
    )


# ---------- Atmosphere Director ----------

ATMOSPHERE_DIRECTOR = "the Atmosphere Director"
WEATHER = ("clear", "rain", "fog", "dust", "snow", "ash", "embers")
WEATHER_LOOKS = (
    "clear (no particles), rain (falling streaks), fog (haze only, no particles), dust (drifting sand), "
    "snow (falling flakes), ash (falling grey flakes), embers (rising glowing sparks)"
)


class LevelMood(BaseModel):
    level_id: str
    weather: str = Field(description="one of: " + WEATHER_LOOKS)
    fog: float = Field(ge=0, le=1, description="how much drifting haze, 0 none to 1 thick")
    tint: str = Field(pattern=HEX, description="colour grade laid softly over the whole screen")
    vignette: float = Field(ge=0, le=1, description="how dark the screen edges get, 0.2 subtle to 0.8 heavy")
    sun: float = Field(ge=0, le=1, description="strength of daylight shading on sprites, 0 overcast to 1 harsh sun")


class Atmosphere(BaseModel):
    levels: list[LevelMood]


def atmosphere_prompt(brief: GameBrief, plan: ArtPlan, world: dict) -> str:
    levels = [
        {
            "level_id": l["id"], "name": l["name"], "theme": l.get("theme", ""),
            "lighting": (l.get("layout") or {}).get("lighting", ""), "music_mood": (l.get("layout") or {}).get("music_mood", ""),
        }
        for l in world["world"]["levels"]
    ]
    return (
        f"GAME\n{brief.render()}\n\nSTYLE: {plan.style_name}. {plan.style_summary}\n"
        f"LIGHTING: day {plan.lighting.day_light}, night {plan.lighting.night_light}\n\n"
        f"LEVELS\n{json.dumps(levels, indent=1)}\n\n"
        "YOUR TASK\nSet the atmosphere of every level: weather particles (" + WEATHER_LOOKS + "), drifting fog, "
        "a colour grade (tint), a vignette and how strong the sun shades sprites. Make each level feel different and "
        "match its theme and lighting, but keep the game readable: fog at most 0.6, vignette at most 0.7, tints "
        "close to the style's colours. One entry per level id."
    )


def atmosphere_check(world: dict) -> Callable[[Atmosphere], str | None]:
    ids = sorted(l["id"] for l in world["world"]["levels"])

    def check(value: Atmosphere) -> str | None:
        problems = []
        got = sorted(m.level_id for m in value.levels)
        if got != ids:
            problems.append(f"one entry for each level id {ids}, got {got}")
        bad = [m.level_id for m in value.levels if m.weather not in WEATHER]
        if bad:
            problems.append(f"weather must be one of {list(WEATHER)} (levels {bad})")
        for mood in value.levels:
            mood.fog, mood.vignette = min(mood.fog, 0.6), min(mood.vignette, 0.7)
        return "; ".join(problems) or None

    return check


# ---------- Critic ----------


class ArtIssue(BaseModel):
    asset: str = Field(description="the asset id")
    problem: str
    fix: str = Field(description="a concrete change the artist should make")


class ArtReview(BaseModel):
    score: int = Field(ge=1, le=10, description="how good and consistent the art looks, 1-10")
    summary: str
    strengths: list[str] = Field(max_length=4)
    issues: list[ArtIssue] = Field(max_length=8)


def critique_prompt(brief: GameBrief, plan: ArtPlan, layout: list[list[AssetSpec | None]], has_screens: bool) -> str:
    cells = []
    for r, row in enumerate(layout, start=1):
        for c, spec in enumerate(row, start=1):
            if spec is not None:
                cells.append(f"row {r}, column {c}: {spec.id} ({spec.kind}) - {spec.name}: {spec.brief[:90]}")
    screens = (
        "The next images are in-game screenshots of every level (the first one also at night)."
        if has_screens
        else "No in-game screenshots are available."
    )
    return (
        f"GAME\n{brief.render()}\n\nSTYLE: {plan.style_name}. {plan.style_summary}\n\n"
        "The first image is a contact sheet of every asset. Tiles are shown repeated 2x2 so you can check that "
        f"they repeat seamlessly; sprites are on a grey checkerboard. Its grid:\n" + "\n".join(cells) + f"\n\n{screens}\n\n"
        "YOUR TASK\nReview the art like a lead artist. Flag only real problems: a character that doesn't read as "
        "what it should be, sprites that don't stand out from the ground in the screenshots, a tile with a visible "
        "seam or too much contrast, shapes that look broken or random, colours that clash with the style. Use the "
        "exact asset ids. At most 8 issues, worst first."
    )


def critique_check(specs: list[AssetSpec]) -> Callable[[ArtReview], str | None]:
    ids = {s.id for s in specs}

    def check(review: ArtReview) -> str | None:
        unknown = sorted({i.asset for i in review.issues} - ids)
        return f"unknown asset ids {unknown}; use ids from the grid" if unknown else None

    return check
