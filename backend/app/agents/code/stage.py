"""The 2.5D stage: animated 3D characters and 3D props that dress the 2D game.

The game still plays in 2D (physics, agent scripts, rules, play-tests are unchanged). When the free 3D asset
library is installed (tools/assets: Quaternius' Ultimate Animated Character Pack and Kenney's city, survival
and car kits, all CC0), the framework draws it as a 3D world seen from an angled camera instead: every
character is a rigged model with real animations, props are 3D models, and light and shadows are real.

This module picks the models (casting and set dressing) and lists the files the game needs.
"""

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

from app.core.config import settings

ASSET_ROOT = Path(__file__).resolve().parents[4] / "tools" / "assets"
CHARACTERS = "characters/Ultimate Animated Character Pack - Nov 2019/FBX"
KITS = {
    "survival": "kenney/kenney_survival-kit/Models/GLB format",
    "roads": "kenney/kenney_city-kit-roads_2.2/Models/GLB format",
    "commercial": "kenney/kenney_city-kit-commercial_2.1/Models/GLB format",
    "suburban": "kenney/kenney_city-kit-suburban_2.0/Models/GLB format",
    "cars": "kenney/kenney_car-kit/Models/GLB format",
}
PROJECT_DIR = "assets3d"

# Casting: (words in the character's description, model). First match wins; female variants are used
# when the description reads as a woman.
PEOPLE = [
    (("doctor", "scientist", "medic", "nurse", "physician", "lab coat"), "Doctor_{sex}_Young"),
    (("old", "elder", "veteran"), "OldClassy_{sex}"),
    (("soldier", "military", "tactical", "army", "marine", "commando", "mercenary"), "Soldier_{sex}"),
    (("guard", "police", "warden", "security"), "BlueSoldier_{sex}"),
    (("worker", "engineer", "mechanic", "builder", "construction"), "Worker_{sex}"),
    (("chef", "cook"), "Chef_{sex}"),
    (("cowboy", "ranger", "hunter"), "Cowboy_{sex}"),
    (("ninja", "assassin", "thief"), "Ninja_{sex}"),
    (("knight", "armor", "armour", "plate"), "Knight_Golden_{sex}"),
    (("pirate", "sailor"), "Pirate_{sex}"),
    (("suit", "business", "agent"), "Suit_{sex}"),
    (("viking", "barbarian"), "Viking_{sex}"),
    (("wizard", "mage", "sorcer"), "Wizard"),
    (("witch",), "Witch"),
    (("goblin", "imp"), "Goblin_{sex}"),
    (("elf",), "Elf"),
]
CASUAL = ["Casual_{sex}", "Casual2_{sex}", "Casual3_{sex}"]
MONSTERS = [
    (("wolf", "jackal", "hyena"), "Wolf"),
    (("boar", "pig", "warthog"), "Pig"),
    (("deer", "antelope", "gazelle", "zebra"), "Zebra"),
    (("buffalo", "bison", "bull"), "Cow"),
    (("stag", "elk", "horse"), "Horse"),
    (("goat", "sheep"), "Sheep"),
    (("panther", "leopard", "tiger", "lion", "jaguar", "cat"), "Cat"),
    (("dog",), "Dog"),
    (("zombie", "undead", "infected", "ghoul", "walker", "shambler", "rotting", "corpse"), "Zombie_{sex}"),
    (("goblin", "imp"), "Goblin_{sex}"),
    (("knight", "armor", "armour", "warden", "guardian"), "Knight_Male"),
    (("skeleton",), "Zombie_Male"),
]
FEMALE = re.compile(r"\b(she|her|woman|women|female|girl|lady|mother|sister|queen|nurse)\b", re.I)

# Set dressing: (words in the prop id/name, kit model, glows at night). Flat props get no 3D model.
PROPS = [
    (("police",), "cars/police", False),
    (("ambulance",), "cars/ambulance", False),
    (("truck",), "cars/truck", False),
    (("van",), "cars/van", False),
    (("taxi",), "cars/taxi", False),
    (("car", "vehicle", "sedan", "wreck"), "cars/sedan", False),
    (("tire", "wheel"), "cars/debris-tire", False),
    (("dumpster", "trash", "bin", "garbage"), "roads/dumpster", False),
    (("cone",), "roads/construction-cone", False),
    (("barrier", "roadblock", "blockade"), "roads/construction-barrier", False),
    (("lamp", "streetlight", "street_light", "light"), "roads/light-curved", True),
    (("pole", "tower", "antenna", "radio"), "roads/electricity-pole", False),
    (("sign",), "roads/road-sign-warning", False),
    (("campfire", "fire", "brazier", "torch"), "survival/campfire-pit", True),
    (("lantern",), "survival/campfire-stand", True),
    (("barrel", "drum", "keg"), "survival/barrel", False),
    (("crate", "box", "supply", "cargo", "chest", "case"), "survival/box-large", False),
    (("fence", "wire", "barricade"), "survival/fence-fortified", False),
    (("tent",), "survival/tent", False),
    (("bed", "stretcher", "cot", "bedroll"), "survival/bedroll-frame", False),
    (("workbench", "bench", "table", "desk", "generator", "machine", "anvil"), "survival/workbench", False),
    (("tree", "bush"), "survival/tree", False),
    (("dead_tree", "trunk"), "survival/tree-trunk", False),
    (("rock", "stone", "boulder", "concrete", "slab"), "survival/rock-a", False),
    (("log", "plank", "wood"), "survival/resource-planks", False),
    (("bucket", "can"), "survival/bucket", False),
    (("planter", "plant", "pot"), "suburban/planter", False),
]
# Real-world sizes for kit models (by name prefix): ("w", metres wide) or ("h", metres tall), so a barrel is
# barrel-sized whatever the 2D art plan said.
REAL_SIZE = {
    "cars/": ("w", 3.6), "cars/debris-tire": ("w", 0.7), "cars/cone": ("h", 0.5), "cars/box": ("w", 0.6),
    "roads/dumpster": ("w", 1.9), "roads/construction-cone": ("h", 0.6), "roads/construction-barrier": ("w", 1.6),
    "roads/construction-fence": ("w", 2.2), "roads/construction-light": ("h", 2.0), "roads/light": ("h", 4.6),
    "roads/electricity": ("h", 6.5), "roads/traffic-light": ("h", 3.8), "roads/sign": ("h", 2.6),
    "survival/barrel": ("h", 1.0), "survival/box-large": ("w", 1.0), "survival/box": ("w", 0.6), "survival/chest": ("w", 0.9),
    "survival/bucket": ("h", 0.45), "survival/bottle": ("h", 0.35), "survival/campfire": ("w", 1.3),
    "survival/fence": ("w", 2.2), "survival/tent": ("w", 2.6), "survival/bedroll": ("w", 2.0),
    "survival/workbench": ("w", 1.7), "survival/tree": ("h", 4.5), "survival/rock": ("w", 1.2),
    "survival/tree-log": ("w", 2.2), "survival/tree-log-small": ("w", 1.3), "survival/tree-trunk": ("h", 0.8),
    "survival/tree-autumn-trunk": ("h", 0.8), "survival/resource-stone": ("w", 0.7), "survival/resource-stone-large": ("w", 1.1),
    "survival/resource": ("w", 1.2), "survival/signpost": ("h", 2.0), "survival/metal-panel": ("h", 1.9),
    "survival/grass": ("w", 0.8), "survival/patch-grass": ("w", 1.6),
    "suburban/fence": ("w", 2.4), "suburban/planter": ("w", 1.2), "suburban/tree-large": ("h", 5.5), "suburban/tree-small": ("h", 3.2),
}


def real_size(model: str) -> list | None:
    best = max((p for p in REAL_SIZE if model.startswith(p)), key=len, default=None)
    return list(REAL_SIZE[best]) if best else None


FLAT = ("puddle", "stain", "blood", "rubble", "debris", "leaves", "grass", "rug", "mat", "manhole", "crack",
        "graffiti", "decal", "paper", "oil", "water")
BACKDROP = [f"commercial/low-detail-building-{c}" for c in "abcdefghijklmn"] + [
    "commercial/low-detail-building-wide-a", "commercial/low-detail-building-wide-b",
]


# ---------- What the Casting Agent and the Set Dresser choose from ----------

CHARACTER_CATALOG = {
    "Casual_Male": "young man in a t-shirt and jeans", "Casual_Female": "young woman in a t-shirt and jeans",
    "Casual2_Male": "man in a hoodie and cargo pants", "Casual2_Female": "woman in a jacket and trousers",
    "Casual3_Male": "man in a dark hoodie", "Casual3_Female": "woman in a dark top", "Casual_Bald": "bald man in casual clothes",
    "Soldier_Male": "male soldier in green camouflage", "Soldier_Female": "female soldier in green camouflage",
    "BlueSoldier_Male": "male guard or police officer in a blue uniform", "BlueSoldier_Female": "female guard or police officer in a blue uniform",
    "Doctor_Male_Young": "young male doctor in a white lab coat", "Doctor_Female_Young": "young female doctor or scientist in a white lab coat",
    "Doctor_Male_Old": "older male doctor in a lab coat", "Doctor_Female_Old": "older female doctor in a lab coat",
    "Worker_Male": "male worker or engineer in overalls and a hard hat", "Worker_Female": "female worker or engineer in overalls and a hard hat",
    "Chef_Male": "male cook in whites", "Chef_Female": "female cook in whites",
    "Cowboy_Male": "cowboy or ranger with a hat", "Cowboy_Female": "cowgirl or ranger with a hat",
    "OldClassy_Male": "elderly man in a classy suit", "OldClassy_Female": "elderly woman in a classy dress",
    "Suit_Male": "man in a business suit", "Suit_Female": "woman in a business suit",
    "Ninja_Male": "ninja in black", "Ninja_Female": "female ninja in black", "Ninja_Sand": "ninja in sand-coloured robes", "Ninja_Sand_Female": "female ninja in sand-coloured robes",
    "Knight_Male": "knight in steel armour", "Knight_Golden_Male": "knight in golden armour", "Knight_Golden_Female": "female knight in golden armour",
    "Viking_Male": "viking warrior", "Viking_Female": "female viking warrior", "Pirate_Male": "pirate", "Pirate_Female": "female pirate",
    "Kimono_Male": "man in a kimono", "Kimono_Female": "woman in a kimono",
    "Wizard": "old wizard in robes", "Witch": "witch in a pointed hat", "Elf": "elf", "Goblin_Male": "green goblin", "Goblin_Female": "female green goblin",
    "Zombie_Male": "male zombie: green skin, torn clothes", "Zombie_Female": "female zombie: green skin, torn clothes",
}

# Animals (Quaternius animal packs, CC0): file, real height in metres, height as drawn at scale 1,
# turn needed to face +Z (degrees), and what they can stand in for.
ANIMAL_V2 = "animals/vol2/Animal Pack Vol.2 by @Quaternius/FBX"
ANIMAL_FARM = "animals/farm/Farm Animals by @Quaternius/FBX"
ANIMALS = {
    "Wolf": (f"{ANIMAL_V2}/Wolf.fbx", 0.95, 5.23, 90, "wolf; also jackal, hyena, wild dog"),
    "Dog": (f"{ANIMAL_V2}/Dog.fbx", 0.7, 4.375, 90, "dog"),
    "Cat": (f"{ANIMAL_V2}/Cat.fbx", 0.5, 4.45, 90, "cat; also a small wild cat"),
    "Zebra": (f"{ANIMAL_FARM}/Zebra.fbx", 1.5, 7.11, 0, "zebra; also deer, antelope, gazelle"),
    "Horse": (f"{ANIMAL_FARM}/Horse.fbx", 1.7, 6.95, 0, "horse; also stag, elk, wild horse"),
    "Cow": (f"{ANIMAL_FARM}/Cow.fbx", 1.5, 5.16, 0, "cow; also buffalo, bison, bull"),
    "Pig": (f"{ANIMAL_FARM}/Pig.fbx", 0.9, 4.61, 0, "pig; also wild boar, warthog"),
    "Sheep": (f"{ANIMAL_FARM}/Sheep.fbx", 0.9, 4.375, 0, "sheep; also goat"),
    "Llama": (f"{ANIMAL_FARM}/Llama.fbx", 1.8, 5.86, 0, "llama; also alpaca, camel"),
}
CHARACTER_CATALOG.update({name: f"animal: {text}" for name, (_, _, _, _, text) in ANIMALS.items()})
# People in the character pack are drawn 3.28 units tall at scale 1.
PEOPLE_SCALE = 1.75 / 3.28


def model_info(name: str) -> dict:
    """How the stage sizes and turns a character model."""
    if name in ANIMALS:
        _, metres, drawn, yaw, _ = ANIMALS[name]
        return {"scale": round(metres / drawn, 5), "yaw": yaw, "animal": True}
    return {"scale": round(PEOPLE_SCALE, 5), "yaw": 0, "animal": False}
# Prop models the Set Dresser may pick (kit/name), with the words that describe them.
PROP_SKIP = ("road-", "bridge", "kart-", "wheel-", "building-", "low-detail", "detail-", "debris-bolt", "debris-nut",
             "debris-plate", "race", "tractor", "floor", "structure", "tool-", "fish", "path-", "driveway", "tile-")


def prop_catalog() -> list[str]:
    models = []
    for kit, folder in KITS.items():
        if kit == "commercial":
            continue
        for path in sorted((ASSET_ROOT / folder).glob("*.glb")):
            if not any(path.stem.startswith(skip) or skip in path.stem for skip in PROP_SKIP):
                models.append(f"{kit}/{path.stem}")
    return models


def available() -> bool:
    """Is the 3D library installed, and is the 2.5D view wanted?"""
    return settings.game_view.lower() != "2d" and (ASSET_ROOT / CHARACTERS / "Zombie_Male.fbx").exists()


def _pick(seed: str, options: list[str]) -> str:
    return options[int(hashlib.md5(seed.encode()).hexdigest(), 16) % len(options)]


def _sexed(model: str, text: str, seed: str) -> str:
    return model.replace("{sex}", "Female" if FEMALE.search(text) else "Male")


def _person(text: str, seed: str) -> str:
    lowered = text.lower()
    for words, model in PEOPLE:
        if any(w in lowered for w in words):
            return _sexed(model, text, seed)
    return _sexed(_pick(seed, CASUAL), text, seed)


def _monster(text: str, seed: str) -> str:
    lowered = text.lower()
    for words, model in MONSTERS:
        if any(w in lowered for w in words):
            # Zombies alternate between the male and female model unless the text says.
            if model == "Zombie_{sex}" and not FEMALE.search(text):
                return _pick(seed, ["Zombie_Male", "Zombie_Female"])
            return _sexed(model, text, seed)
    return _person(text, seed)  # a human enemy (raider, bandit...)


def _tint(seed: str) -> str:
    """A gentle per-type colour shift so enemies that share a model still look different."""
    palette = ["#ffffff", "#b8d6a8", "#d8b8a0", "#a8b8d8", "#d0a8c8", "#c8c8a0"]
    return _pick(seed, palette)


def cast(world: dict[str, Any]) -> dict[str, Any]:
    chars = world["characters"]
    player = chars["player"]
    enemies = {}
    used: dict[str, int] = {}
    for enemy in chars["enemies"]:
        text = f"{enemy['name']} {enemy['description']} {enemy['appearance']}"
        model = _monster(text, enemy["id"])
        used[model] = used.get(model, 0) + 1
        enemies[enemy["id"]] = {
            "model": model,
            # The first enemy of a model keeps its colours; later ones are tinted to tell them apart.
            "tint": "#ffffff" if used[model] == 1 else _tint(enemy["id"]),
        }
    return {
        "player": {"model": _person(f"{player['name']} {player['description']} {player['appearance']}", player["id"])},
        "enemies": enemies,
        "npcs": {n["id"]: {"model": _person(f"{n['name']} {n['role']} {n['appearance']}", n["id"])} for n in chars["npcs"]},
    }


def dress(prop_ids: list[str]) -> dict[str, Any]:
    props = {}
    for prop_id in prop_ids:
        lowered = prop_id.lower()
        if any(w in lowered for w in FLAT):
            continue
        for words, model, glows in PROPS:
            if any(w in lowered for w in words):
                props[prop_id] = {"model": model, "glow": glows}
                break
        else:
            props[prop_id] = {"model": "survival/box-large", "glow": False}
    return props


# Words in an ability that mean the player really uses this weapon.
WEAPON_WORDS = {
    "spear": ("spear", "javelin", "throw"), "bow": ("bow", "arrow", "archer"), "knife": ("knife", "dagger", "blade", "stab"),
    "sword": ("sword", "blade", "slash"), "axe": ("axe", "hatchet", "chop"), "club": ("club", "stick", "staff", "bash"),
    "pistol": ("pistol", "gun", "shoot", "fire"), "rifle": ("rifle", "gun", "shoot", "fire"), "torch": ("torch", "fire", "light"),
}


def armed(world: dict[str, Any], moves: dict[str, Any]) -> dict[str, Any]:
    """The player visibly holds a weapon only if one of their abilities uses it (no spear before they have one)."""
    player = moves.get("player")
    if not isinstance(player, dict) or player.get("weapon", "none") == "none":
        return moves
    abilities = world.get("characters", {}).get("player", {}).get("abilities", [])
    text = " ".join(f"{a.get('id', '')} {a.get('name', '')} {a.get('description', '')}" for a in abilities).lower()
    words = WEAPON_WORDS.get(player["weapon"], (player["weapon"],))
    if any(w in text for w in words):
        return moves
    return {**moves, "player": {**player, "weapon": "none"}}


def stage_data(world: dict[str, Any], art: dict[str, Any] | None) -> dict[str, Any]:
    """The models for this game: the Casting Agent's and Set Dresser's picks (art["stage"]), with the
    word-matching rules filling in anything they haven't picked (e.g. a character added since)."""
    prop_ids = [f"prop_{p['id']}" for p in (art or {}).get("plan", {}).get("props", [])]
    cast_list = cast(world)
    props = dress(prop_ids)
    chosen = (art or {}).get("stage") or {}
    for group in ("enemies", "npcs"):
        for character_id, pick in chosen.get("cast", {}).get(group, {}).items():
            if character_id in cast_list[group] and pick.get("model") in CHARACTER_CATALOG:
                cast_list[group][character_id] = {**cast_list[group][character_id], **pick}
    player_pick = chosen.get("cast", {}).get("player", {})
    if player_pick.get("model") in CHARACTER_CATALOG:
        cast_list["player"] = player_pick
    catalog = set(prop_catalog())
    for prop_id, pick in chosen.get("props", {}).items():
        if prop_id in props or prop_id in prop_ids:
            if pick.get("model") == "none":
                props.pop(prop_id, None)
            elif pick.get("model") in catalog:
                props[prop_id] = {"model": pick["model"], "glow": bool(pick.get("glow", False))}
    characters = sorted(
        {cast_list["player"]["model"]}
        | {e["model"] for e in cast_list["enemies"].values()}
        | {n["model"] for n in cast_list["npcs"].values()}
    )
    models = sorted({p["model"] for p in props.values()} | set(BACKDROP))
    return {
        "scale": 1.5,  # metres per tile
        # The Animation Director's camera and per-character moves (the stage has defaults for anything missing).
        "camera": chosen.get("camera") or {},
        "moves": armed(world, chosen.get("moves") or {}),
        "cast": cast_list,
        "props": {k: {**v, "size": real_size(v["model"])} for k, v in props.items()},
        "backdrop": BACKDROP,
        "characters": characters,
        "character_models": {name: model_info(name) for name in characters},
        "models": models,
    }


def asset_sources(stage: dict[str, Any]) -> dict[str, Path]:
    """Every binary file the game needs, as {project path: library file}."""
    sources: dict[str, Path] = {}
    for name in stage.get("characters", []):
        source = ASSET_ROOT / ANIMALS[name][0] if name in ANIMALS else ASSET_ROOT / CHARACTERS / f"{name}.fbx"
        sources[f"{PROJECT_DIR}/characters/{name}.fbx"] = source
    kits = set()
    for model in stage.get("models", []):
        kit, name = model.split("/", 1)
        kits.add(kit)
        sources[f"{PROJECT_DIR}/{kit}/{name}.glb"] = ASSET_ROOT / KITS[kit] / f"{name}.glb"
    for kit in kits:
        sources[f"{PROJECT_DIR}/{kit}/Textures/colormap.png"] = ASSET_ROOT / KITS[kit] / "Textures" / "colormap.png"
    return {path: source for path, source in sources.items() if source.exists()}


def binary_files(files: dict[str, str]) -> dict[str, Path]:
    """The library files a set of game files needs (empty for 2D games)."""
    if "data/stage.json" not in files:
        return {}
    return asset_sources(json.loads(files["data/stage.json"]))


def copy_assets(files: dict[str, str], directory: Path) -> None:
    for relative, source in binary_files(files).items():
        target = directory / relative
        if target.exists() and target.stat().st_size == source.stat().st_size:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


# ---------- The library installs itself ----------

OPEN_GAME_ART = "https://opengameart.org/sites/default/files/"
# (zip on OpenGameArt, folder under tools/assets it unpacks to, a file that shows it is installed)
LIBRARY = [
    ("ultimate_animated_character_pack_by_quaternius.zip", "characters", f"{CHARACTERS}/Zombie_Male.fbx"),
    ("kenney_survival-kit.zip", "kenney/kenney_survival-kit", f"{KITS['survival']}/barrel.glb"),
    ("kenney_city-kit-roads_2.2.zip", "kenney/kenney_city-kit-roads_2.2", f"{KITS['roads']}/dumpster.glb"),
    ("kenney_city-kit-commercial_2.1.zip", "kenney/kenney_city-kit-commercial_2.1", f"{KITS['commercial']}/building-a.glb"),
    ("kenney_city-kit-suburban_2.0.zip", "kenney/kenney_city-kit-suburban_2.0", f"{KITS['suburban']}/planter.glb"),
    ("kenney_car-kit_3.1.zip", "kenney/kenney_car-kit", f"{KITS['cars']}/sedan.glb"),
    ("Animal%20Pack%20Vol.2%20by%20%40Quaternius.zip", "animals/vol2", f"{ANIMAL_V2}/Wolf.fbx"),
    ("Farm%20Animals%20by%20%40Quaternius.zip", "animals/farm", f"{ANIMAL_FARM}/Zebra.fbx"),
]


def ensure_library() -> list[str]:
    """Download and unpack any missing pack (all CC0). Returns what was installed."""
    import io
    import logging
    import zipfile

    import httpx

    log = logging.getLogger(__name__)
    installed = []
    for zip_name, folder, marker in LIBRARY:
        if (ASSET_ROOT / marker).exists():
            continue
        log.info("Downloading the free 3D library: %s", zip_name)
        try:
            with httpx.Client(timeout=300, follow_redirects=True) as client:
                data = client.get(OPEN_GAME_ART + zip_name).raise_for_status().content
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                archive.extractall(ASSET_ROOT / folder)
            installed.append(zip_name)
        except Exception as error:  # the game falls back to the 2D look until this works
            log.warning("Couldn't install %s: %s", zip_name, error)
    return installed
