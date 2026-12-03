"""The 3D crew: a Casting Agent picks an animated model for every character, a Set Dresser picks a 3D
model for every prop, and a Stage Critic looks at screenshots of the 3D view and flags what reads wrong,
which goes back to them. Their picks are stored in the art document as "stage" (see code/stage.py)."""

import json
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from app.agents.code import stage as S
from app.agents.runtime import GameBrief

CASTING_AGENT = "the Casting Agent"
SET_DRESSER = "the Set Dresser"
STAGE_CRITIC = "the Stage Critic"


class CastPick(BaseModel):
    character_id: str
    model: str = Field(description="one model name from the catalog")
    reason: str = Field(description="a few words")


class Casting(BaseModel):
    picks: list[CastPick]


class PropPick(BaseModel):
    prop_id: str
    model: str = Field(description="one model from the catalog, or none for flat things lying on the ground")
    glow: bool = Field(description="true if it gives off light at night (lamps, fires, lanterns)")


class SetDressing(BaseModel):
    picks: list[PropPick]


class StageIssue(BaseModel):
    target: str = Field(description="cast:<character id> or prop:<prop id>")
    problem: str
    fix: str = Field(description="what model or kind of model would fit")


class StageReview(BaseModel):
    score: int = Field(ge=1, le=10)
    summary: str
    issues: list[StageIssue] = Field(max_length=6)


def characters(world: dict) -> list[dict[str, str]]:
    chars = world["characters"]
    p = chars["player"]
    out = [{"id": "player", "role": "player", "who": f"{p['name']}: {p['appearance']} {p['description']}"}]
    out += [{"id": e["id"], "role": "enemy", "who": f"{e['name']}: {e['appearance']} {e['description']}"} for e in chars["enemies"]]
    out += [{"id": n["id"], "role": "npc", "who": f"{n['name']}: {n['appearance']} {n['role']}"} for n in chars["npcs"]]
    return out


def casting_prompt(brief: GameBrief, world: dict, feedback: dict[str, list[str]] | None = None, current: dict | None = None) -> str:
    catalog = "\n".join(f"- {name}: {text}" for name, text in S.CHARACTER_CATALOG.items())
    cast = "\n".join(f"- id '{c['id']}' ({c['role']}): {c['who'][:260]}" for c in characters(world))
    text = (
        f"GAME\n{brief.render()}\n\nCHARACTERS\n{cast}\n\nANIMATED 3D MODELS YOU CAN USE\n{catalog}\n\n"
        "YOUR TASK\nCast every character: pick the model that best matches who they are and how they look. "
        "Animals use an animal model (the catalog says what each can stand in for, e.g. a wild boar is the Pig). "
        "Monsters and undead must use a monster model: anyone infected, undead, reanimated, mutated or turned "
        "into a creature uses a zombie model (or goblin for small creatures), even if they used to be a guard, "
        "orderly or doctor. People use a human model of the right sex and job. Different enemy types may share a "
        "model (code tints and sizes them apart). "
        f"Use exactly these ids: {[c['id'] for c in characters(world)]}."
    )
    if current:
        text += "\n\nCURRENT CASTING\n" + json.dumps(current, indent=1)
    if feedback:
        notes = "\n".join(f"- {target}: {note}" for target, notes in feedback.items() for note in notes)
        text += f"\n\nRECAST\nLooking at the game, these picks don't work; fix them:\n{notes}"
    return text


def casting_check(world: dict) -> Callable[[Casting], str | None]:
    wanted = sorted(c["id"] for c in characters(world))

    def check(value: Casting) -> str | None:
        got = sorted(p.character_id for p in value.picks)
        if got != wanted:
            return f"one pick for each of {wanted}, got {got}"
        bad = [p.model for p in value.picks if p.model not in S.CHARACTER_CATALOG]
        return f"unknown models {bad}; use names from the catalog exactly" if bad else None

    return check


def dressing_prompt(brief: GameBrief, props: list[dict], feedback: dict[str, list[str]] | None = None) -> str:
    catalog = ", ".join(S.prop_catalog())
    listing = "\n".join(f"- id 'prop_{p['id']}': {p['name']}. {p['description'][:160]} ({p['size']} tiles wide)" for p in props)
    text = (
        f"GAME\n{brief.render()}\n\nPROPS IN THE LEVELS\n{listing}\n\n3D MODELS YOU CAN USE\n{catalog}\n\n"
        "YOUR TASK\nPick the 3D model that best stands in for each prop (closest look and size). Use \"none\" for "
        "flat things lying on the ground (puddles, stains, graffiti, rubble, leaves). Say which ones glow at night. "
        f"Use exactly these ids: {['prop_' + p['id'] for p in props]}."
    )
    if feedback:
        notes = "\n".join(f"- {target}: {note}" for target, notes in feedback.items() for note in notes)
        text += f"\n\nREDRESS\nLooking at the game, these picks don't work; fix them:\n{notes}"
    return text


def dressing_check(props: list[dict]) -> Callable[[SetDressing], str | None]:
    wanted = sorted(f"prop_{p['id']}" for p in props)
    catalog = set(S.prop_catalog())

    def check(value: SetDressing) -> str | None:
        got = sorted(p.prop_id for p in value.picks)
        if got != wanted:
            return f"one pick for each of {wanted}, got {got}"
        bad = [p.model for p in value.picks if p.model != "none" and p.model not in catalog]
        return f"unknown models {bad[:6]}; use names from the catalog exactly, or none" if bad else None

    return check


def stage_dict(casting: Casting | None, dressing: SetDressing | None, previous: dict | None = None) -> dict[str, Any]:
    """The art document's "stage" entry, merging new picks over earlier ones."""
    result: dict[str, Any] = json.loads(json.dumps(previous or {"cast": {"enemies": {}, "npcs": {}}, "props": {}}))
    result.setdefault("cast", {}).setdefault("enemies", {})
    result["cast"].setdefault("npcs", {})
    result.setdefault("props", {})
    if casting is not None:
        roles = {}
        for pick in casting.picks:
            roles[pick.character_id] = {"model": pick.model, "reason": pick.reason}
        for character_id, pick in roles.items():
            if character_id == "player":
                result["cast"]["player"] = pick
            elif character_id in result["cast"]["npcs"] or character_id.startswith("npc"):
                result["cast"]["npcs"][character_id] = pick
            else:
                result["cast"]["enemies"][character_id] = pick
    if dressing is not None:
        for pick in dressing.picks:
            result["props"][pick.prop_id] = {"model": pick.model, "glow": pick.glow}
    return result


def split_roles(world: dict, stage: dict) -> dict:
    """Put each cast pick under the right role (the casting list mixes them)."""
    enemy_ids = {e["id"] for e in world["characters"]["enemies"]}
    npc_ids = {n["id"] for n in world["characters"]["npcs"]}
    cast = stage.get("cast", {})
    everyone = {**cast.get("enemies", {}), **cast.get("npcs", {})}
    stage.setdefault("camera", None)
    stage.setdefault("moves", None)
    stage["cast"] = {
        "player": cast.get("player", {}),
        "enemies": {k: v for k, v in everyone.items() if k in enemy_ids},
        "npcs": {k: v for k, v in everyone.items() if k in npc_ids},
    }
    return stage


def review_prompt(brief: GameBrief, world: dict, stage: dict) -> str:
    cast = split_roles(world, json.loads(json.dumps(stage))).get("cast", {})
    lines = [f"- cast:player → {cast.get('player', {}).get('model', '?')}"]
    lines += [f"- cast:{k} → {v.get('model')}" for k, v in cast.get("enemies", {}).items()]
    lines += [f"- cast:{k} → {v.get('model')}" for k, v in cast.get("npcs", {}).items()]
    lines += [f"- prop:{k} → {v.get('model')}" for k, v in stage.get("props", {}).items()]
    people = "\n".join(f"- {c['id']} ({c['role']}): {c['who'][:180]}" for c in characters(world))
    return (
        f"GAME\n{brief.render()}\n\nCHARACTERS\n{people}\n\nWHO IS PLAYED BY WHICH 3D MODEL\n" + "\n".join(lines) + "\n\n"
        "The images are screenshots of the game's 3D view (an angled top-down camera, stylized low-poly models).\n\n"
        "YOUR TASK\nReview the casting and set dressing like a game director. Flag only clear mistakes: a monster "
        "played by a normal person, a character whose model contradicts their description (wrong sex, wrong job), "
        "a prop model that doesn't fit the place. Use the exact targets above. At most 6 issues, worst first."
    )


def review_check(stage_targets: list[str]) -> Callable[[StageReview], str | None]:
    allowed = set(stage_targets)

    def check(value: StageReview) -> str | None:
        unknown = sorted({i.target for i in value.issues} - allowed)
        return f"unknown targets {unknown}; use cast:<id> or prop:<id> from the list" if unknown else None

    return check


def targets(world: dict, stage: dict) -> list[str]:
    ids = ["cast:" + c["id"] for c in characters(world)]
    return ids + ["prop:" + p for p in stage.get("props", {})]


# ---------- Animation Director: camera and how every character moves ----------

ANIMATION_DIRECTOR = "the Animation Director"
WEAPONS = ("none", "spear", "knife", "sword", "axe", "club", "bow", "pistol", "rifle", "torch")
CLIPS = ["Idle", "Walk", "Walk_Carry", "Punch", "Shoot_OneHanded", "PickUp", "RecieveHit", "Defeat", "Victory", "SitDown", "StandUp"]


class CameraStyle(BaseModel):
    pitch: float = Field(ge=25, le=80, description="degrees the camera looks down: 30 low and cinematic, 45 classic, 75 nearly top-down")
    distance: float = Field(ge=5, le=24, description="metres from the player: 7 close, 11 normal, 18 wide")
    fov: float = Field(ge=30, le=70, description="field of view in degrees")
    lead: float = Field(ge=0, le=3, description="metres the view shifts toward where the player aims")
    follow: float = Field(ge=1, le=12, description="how tightly it follows: 2 floaty, 5 normal, 10 snappy")


class Moves(BaseModel):
    character_id: str
    idle: str = Field(description="clip while standing")
    walk: str = Field(description="clip while moving")
    attack: str = Field(description="clip for a melee attack")
    shoot: str = Field(description="clip for shooting or throwing")
    hit: str = Field(description="clip when hurt")
    die: str = Field(description="clip when killed")
    weapon: str = Field(default="none", description="what they visibly hold: none, spear, knife, sword, axe, club, bow, pistol, rifle or torch")
    walk_speed: float = Field(ge=0.5, le=2.0, description="1 = strides match the ground; under 1 shambling, over 1 brisk")
    action_speed: float = Field(ge=0.5, le=2.5, description="speed of attack/shoot/hit clips")
    size: float = Field(ge=0.6, le=2.5, description="1 = normal human size; bosses bigger")


class Direction3D(BaseModel):
    camera: CameraStyle
    moves: list[Moves]


def direction_prompt(brief: GameBrief, world: dict, current: dict | None = None, request: str | None = None) -> str:
    people = "\n".join(f"- id '{c['id']}' ({c['role']}): {c['who'][:200]}" for c in characters(world))
    text = (
        f"GAME\n{brief.render()}\n\nCHARACTERS\n{people}\n\nANIMATION CLIPS EVERY MODEL HAS: {', '.join(CLIPS)}\n\n"
        "YOUR TASK\nDirect the 2.5D view. Set the camera for this game's feel (tense horror: closer and lower; "
        "tactical: higher and wider), and for every character pick which clip plays for each action, how fast "
        "they walk and act, and how big they are. Zombies shamble (walk_speed below 1), bosses are bigger (size "
        "1.4-2.0). Animals are already modelled at their real-life size: keep their size 1.0 (0.8-1.2 at most) "
        "unless the game calls for a giant beast. Nimble characters are brisk. Characters without weapons attack with Punch; ranged ones shoot "
        "with Shoot_OneHanded. weapon is what a character visibly holds, from their abilities: none if they have no "
        "weapon ability (animals are always none), spear for throwing spears, bow for arrows, knife/sword/axe/club "
        "for melee weapons, pistol/rifle for guns, torch for light. "
        f" Use only the clips listed, and exactly these ids: {[c['id'] for c in characters(world)]}."
    )
    if current:
        text += "\n\nCURRENT DIRECTION\n" + json.dumps(current, indent=1)
    if request:
        text += f"\n\nCHANGE REQUEST\nThe designer asked: \"{request}\"\nChange only what this needs; keep everything else as it is."
    return text


def direction_check(world: dict) -> Callable[[Direction3D], str | None]:
    wanted = sorted(c["id"] for c in characters(world))

    def check(value: Direction3D) -> str | None:
        got = sorted(m.character_id for m in value.moves)
        if got != wanted:
            return f"one moves entry for each of {wanted}, got {got}"
        bad = sorted({c for m in value.moves for c in (m.idle, m.walk, m.attack, m.shoot, m.hit, m.die)} - set(CLIPS))
        if bad:
            return f"unknown clips {bad}; use only {CLIPS}"
        weapons = [m.weapon for m in value.moves if m.weapon not in WEAPONS]
        return f"unknown weapons {weapons}; use one of {list(WEAPONS)}" if weapons else None

    return check


def apply_direction(stage: dict, direction: Direction3D) -> dict:
    stage["camera"] = direction.camera.model_dump()
    stage["moves"] = {m.character_id: m.model_dump(exclude={"character_id"}) for m in direction.moves}
    return stage
