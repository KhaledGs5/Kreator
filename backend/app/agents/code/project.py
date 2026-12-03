"""Assembles a runnable Godot 4 project from the design documents and generated scripts.

The fixed parts (level builder, base classes, HUD, menus) are templates; the data
comes from the world document; the game-specific scripts come from the code agents.
"""

import functools
import json
import re
from pathlib import Path
from typing import Any

TEMPLATE_DIR = Path(__file__).parent / "templates" / "godot"

PLAYER_PATH = "game/player.gd"
PAINTED_TILE_SPAN = 4  # matches app.agents.art.imaging.TILE_SPAN
RULES_PATH = "game/rules.gd"

MOVEMENT = {
    "move_up": ["W", "Up"],
    "move_down": ["S", "Down"],
    "move_left": ["A", "Left"],
    "move_right": ["D", "Right"],
}
RESERVED_KEYS = {"W", "A", "S", "D", "UP", "DOWN", "LEFT", "RIGHT", "ESCAPE"}
FALLBACK_KEYS = ["Q", "E", "R", "F", "G", "Z", "X", "C", "V", "1", "2", "3", "4", "5"]
NAMED_KEYS = {
    "space": "Space",
    "spacebar": "Space",
    "shift": "Shift",
    "ctrl": "Ctrl",
    "control": "Ctrl",
    "alt": "Alt",
    "tab": "Tab",
    "enter": "Enter",
    "return": "Enter",
}


def enemy_path(enemy_id: str) -> str:
    return f"game/enemies/{enemy_id}.gd"


def template_files() -> dict[str, str]:
    files = {}
    for path in TEMPLATE_DIR.rglob("*"):
        if path.is_file():
            files[path.relative_to(TEMPLATE_DIR).as_posix()] = path.read_text(encoding="utf-8")
    return files


def _parse_control(text: str) -> dict[str, Any] | None:
    """Best-effort mapping of a control description ("Left Mouse Button", "F", "Press Space") to an input event."""
    lowered = text.lower()
    if re.search(r"\b(left[\s-]*(mouse|click)|lmb|mouse ?1)\b", lowered):
        return {"type": "mouse", "button": 1}
    if re.search(r"\b(right[\s-]*(mouse|click)|rmb|mouse ?2)\b", lowered):
        return {"type": "mouse", "button": 2}
    if re.search(r"\b(middle[\s-]*(mouse|click)|mmb|mouse ?3)\b", lowered):
        return {"type": "mouse", "button": 3}
    for word, key in NAMED_KEYS.items():
        if re.search(rf"\b{word}\b", lowered):
            return {"type": "key", "key": key}
    single = re.findall(r"(?<![A-Za-z0-9])([A-Za-z0-9])(?![A-Za-z0-9])", text)
    if single:
        return {"type": "key", "key": single[0].upper()}
    return None


RANGED_WORDS = re.compile(r"\b(bow|arrows?|shoot\w*|shot|throw\w*|spear|javelin|gun|pistol|rifle|sling\w*|fire|blast)\b")


def mouse_first(abilities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Players click to shoot: the main ranged attack goes on left click, and a melee attack that wanted
    left click moves to right click (unless something else already has it)."""
    def text(a: dict[str, Any]) -> str:
        return f"{a.get('id', '')} {a.get('name', '')}".replace("_", " ").lower()

    ranged = next((a for a in abilities if RANGED_WORDS.search(text(a))), None)
    if ranged is None or (_parse_control(str(ranged.get("input", ""))) or {}).get("button") == 1:
        return abilities
    right_taken = any((_parse_control(str(a.get("input", ""))) or {}).get("button") == 2 for a in abilities)
    result = []
    for a in abilities:
        control = _parse_control(str(a.get("input", ""))) or {}
        if a is ranged:
            a = {**a, "input": "Left Mouse Button"}
        elif control.get("button") == 1:
            a = {**a, "input": "" if right_taken else "Right Mouse Button"}
        result.append(a)
    return result


def input_bindings(abilities: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Input actions for movement, sprint, interact and every ability; plus a readable label per ability."""
    abilities = mouse_first(abilities)
    actions = [
        {"action": action, "events": [{"type": "key", "key": key} for key in keys]}
        for action, keys in MOVEMENT.items()
    ]
    used: set[str] = set(RESERVED_KEYS)
    used_mouse: set[int] = set()
    labels: dict[str, str] = {}

    def take_fallback() -> dict[str, Any]:
        key = next(k for k in FALLBACK_KEYS if k not in used)
        used.add(key)
        return {"type": "key", "key": key}

    for ability in abilities:
        event = _parse_control(str(ability.get("input", "")))
        if event is None:
            event = take_fallback()
        elif event["type"] == "key":
            if event["key"].upper() in used:
                event = take_fallback()
            else:
                used.add(event["key"].upper())
        elif event["button"] in used_mouse:
            event = take_fallback()
        else:
            used_mouse.add(event["button"])
        actions.append({"action": f"ability_{ability['id']}", "events": [event]})
        labels[ability["id"]] = (
            {1: "Left click", 2: "Right click", 3: "Middle click"}[event["button"]] if event["type"] == "mouse" else event["key"]
        )

    for action, preferred in (("sprint", "Shift"), ("interact", "E")):
        if preferred.upper() in used:
            event = take_fallback()
        else:
            used.add(preferred.upper())
            event = {"type": "key", "key": preferred}
        actions.append({"action": action, "events": [event]})
        # An ability may share the name (a "sprint" ability): keep its label, and file this one apart.
        labels["builtin_" + action if action in labels else action] = event["key"]
    return actions, labels


# A count written into an item's name: "Arrows (x10)", "arrows x10", "10x arrows".
QUANTITY = re.compile(r"\(?\s*(?<![a-z0-9])(?:x\s*(\d+)|(\d+)\s*x)\s*\)?(?![a-z])")


def item_id(name: str) -> str:
    """One spelling per item: 'Scrap Metal' and 'scrap_metal' are the same item, and so are 'Arrows (x10)' and 'arrows'."""
    return re.sub(r"[^a-z0-9]+", "_", QUANTITY.sub(" ", name.lower())).strip("_") or "item"


def item_quantity(name: str) -> int:
    """How many a name stands for: 'Arrows (x10)' is 10 arrows."""
    found = QUANTITY.search(name.lower())
    return min(50, int(found.group(1) or found.group(2))) if found else 1


def item_names(world: dict[str, Any]) -> list[str]:
    """Every item and resource that exists in the game (pickups and enemy drops)."""
    names = set()
    for level in world["world"]["levels"]:
        for placement in level["layout"]["placements"]:
            if placement["kind"] in ("item", "resource"):
                names.add(item_id(placement["ref"]))
    for enemy in world["characters"]["enemies"]:
        names.update(item_id(drop) for drop in enemy.get("drops", []))
    return sorted(names)


def items_in_level(level: dict[str, Any], world: dict[str, Any]) -> dict[str, Any]:
    """How many of each item a player can get in one level: pickups plus possible enemy drops."""
    pickups: dict[str, int] = {}
    drops: dict[str, int] = {}
    enemies = {e["id"]: e for e in world["characters"]["enemies"]}
    for placement in level["layout"]["placements"]:
        if placement["kind"] in ("item", "resource"):
            name = item_id(placement["ref"])
            pickups[name] = pickups.get(name, 0) + 1
        elif placement["kind"] == "enemy_spawn" and placement["ref"] in enemies:
            for drop in enemies[placement["ref"]].get("drops", []):
                name = item_id(drop)
                drops[name] = drops.get(name, 0) + 1
    return {"pickups": pickups, "enemy_drops_up_to": drops}


def _normalized_layout(layout: dict[str, Any]) -> dict[str, Any]:
    placements = [
        {**p, "ref": item_id(p["ref"])} if p["kind"] in ("item", "resource") else p for p in layout["placements"]
    ]
    return {**layout, "placements": placements}


def world_data(gdd: dict[str, Any], world: dict[str, Any]) -> dict[str, Any]:
    """The data file the Godot project reads at runtime (res://data/world.json)."""
    player = world["characters"]["player"]
    actions, labels = input_bindings(player["abilities"])
    own = {a["id"] for a in player["abilities"]}
    help_parts = ["Move: WASD"]
    help_parts += [f"Sprint: {labels['sprint']}"] if "sprint" not in own else []
    help_parts += [f"Interact: {labels.get('builtin_interact', labels['interact'])}"]
    help_parts += [f"{a['name']}: {labels[a['id']]}" for a in player["abilities"]]
    return {
        "title": gdd["concept"]["title"],
        "tagline": gdd["concept"]["tagline"],
        "controls_help": "   ".join(help_parts),
        # What the player carries when the game starts (the character designer's starting inventory).
        "starting_inventory": [item_id(i) for i in player.get("starting_inventory", []) for _ in range(item_quantity(i))],
        "input": actions,
        "levels": [
            {
                "id": level["id"],
                "name": level["name"],
                "connects_to": level["connects_to"],
                "layout": _normalized_layout(level["layout"]),
                "available_items": items_in_level(level, world),
            }
            for level in world["world"]["levels"]
        ],
        "npcs": {npc["id"]: {"name": npc["name"], "dialogue": npc["dialogue"]} for npc in world["characters"]["npcs"]},
        "items": item_names(world),
    }


def project_godot(title: str, engine_version: str, three_d: bool = False) -> str:
    major_minor = ".".join(engine_version.split(".")[:2])
    safe_title = title.replace('"', "'")
    return f"""; Generated by Kreator. Open this folder with Godot {major_minor} or newer.
config_version=5

[application]

config/name="{safe_title}"
run/main_scene="res://scenes/main_menu.tscn"
config/features=PackedStringArray("{major_minor}")
config/icon="res://icon.svg"

[autoload]

GameState="*res://core/game_state.gd"

[display]

window/size/viewport_width=1280
window/size/viewport_height=720
window/stretch/mode="canvas_items"

[audio]

; The games have no sound yet. Starting Windows audio (WASAPI) can hang on some PCs with a
; misbehaving audio device, freezing the game window, so audio stays off until sound is added.
driver/driver="Dummy"

[rendering]

renderer/rendering_method="{"forward_plus" if three_d else "gl_compatibility"}"
renderer/rendering_method.mobile="gl_compatibility"
; Painted art is drawn smaller than it is stored: linear filtering with mipmaps keeps it smooth.
textures/canvas_textures/default_texture_filter=3
"""


def readme(title: str, labels_help: str) -> str:
    return f"""# {title}

Generated by Kreator as a playable 2D prototype.

## Run it
1. Install Godot 4 (https://godotengine.org).
2. In the Godot project manager choose **Import** and select this folder's `project.godot`.
3. Press **F5** to play.

## Controls
{labels_help}

## Where things are
- `game/`: game-specific code written by Kreator's agents (player, enemies, rules). Edit freely.
- `data/world.json`: levels, placements, NPC dialogue and input bindings.
- `core/`: the shared framework (level builder, base classes, HUD, menus).
"""


def art_files(art: dict[str, Any] | None) -> dict[str, str]:
    """An art pack's images and its runtime data (data/art.json).

    Drawn assets are art/<id>.svg; painted ones are art/<id>.webp.b64 (WebP as base64 text, so every project
    file stays text). Painted tiles cover TILE_SPAN world tiles per side, drawn ones 2.
    """
    if not art:
        return {}
    files: dict[str, str] = {}
    tile_spans: dict[str, int] = {}
    for asset in art.get("assets", []):
        if asset.get("webp"):
            files[f"art/{asset['id']}.webp.b64"] = asset["webp"]
            # Normal maps let the game's lights shade painted art (packs from before they existed get one now).
            normal = asset.get("normal") or _normal_map(asset["webp"], asset["kind"] == "tile")
            if normal:
                files[f"art/{asset['id']}.normal.webp.b64"] = normal
            if asset["kind"] == "tile":
                tile_spans[asset["id"]] = PAINTED_TILE_SPAN
        else:
            files[f"art/{asset['id']}.svg"] = asset["svg"]
    present = {asset["id"] for asset in art.get("assets", [])}
    props: dict[str, list[dict[str, Any]]] = {}
    for prop in art.get("plan", {}).get("props", []):
        if f"prop_{prop['id']}" in present:
            props.setdefault(prop["zone_type"], []).append({"id": f"prop_{prop['id']}", "size": prop["size"]})
    plan = art.get("plan", {})
    files["data/art.json"] = json.dumps(
        {
            "style": plan.get("style_name", ""),
            "lighting": plan.get("lighting", {}),
            "props": props,
            "tile_spans": tile_spans,
            # Per level: weather, fog, colour grade, vignette, sun (the game has defaults for missing levels).
            "atmosphere": {mood["level_id"]: mood for mood in art.get("atmosphere", [])},
        },
        indent=2,
    )
    return files


@functools.lru_cache(maxsize=512)
def _normal_map(webp: str, tile: bool) -> str | None:
    try:
        from app.agents.art.imaging import normal_map

        return normal_map(webp, tile=tile)
    except Exception:  # never let lighting extras break a game build
        return None


def assemble(
    gdd: dict[str, Any],
    world: dict[str, Any],
    scripts: dict[str, str],
    engine_version: str,
    art: dict[str, Any] | None = None,
) -> dict[str, str]:
    """All files of the Godot project, keyed by path relative to the project root."""
    data = world_data(gdd, world)
    files = template_files()
    from app.agents.code import stage

    three_d = stage.available()
    files["project.godot"] = project_godot(data["title"], engine_version, three_d)
    if three_d:
        # The 2.5D stage: which animated models and 3D props dress this game (see stage.py).
        files["data/stage.json"] = json.dumps(stage.stage_data(world, art), indent=2)
    files["data/world.json"] = json.dumps(data, indent=2, ensure_ascii=False)
    files["README.md"] = readme(data["title"], data["controls_help"].replace("   ", "\n- ").join(["- ", ""]))
    files.update(art_files(art))
    files.update(scripts)
    return dict(sorted(files.items()))


def write_project(files: dict[str, str], directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for relative, content in files.items():
        target = directory / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    from app.agents.code import stage

    stage.copy_assets(files, directory)  # 3D models and their textures (binary, from the asset library)
