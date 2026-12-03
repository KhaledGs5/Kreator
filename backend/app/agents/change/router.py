"""The Change Router: turns a user's plain-words request into tasks for the agents that own each part.

Every part of the game is a target the router can edit; entities (levels, enemies, NPCs, scripts,
art) can also be created and deleted. Target keys:

  project                     name, description, genre, engine, platform
  gdd.concept | gdd.<section> the design document
  world.plan                  world structure, navigation, every level's outline
  world.level:<id>            a level (layout, objectives...)              create / edit / delete
  char.player                 the player character
  char.enemy:<id>             an enemy type                                create / edit / delete
  char.npc:<id>               an NPC                                       create / edit / delete
  code.player | code.rules    scripts
  code.enemy:<id>             an enemy's script                            create / edit / delete
  art.direction               the art style (palette, rules, props); redraws every asset
  art.atmosphere              weather, fog, colour grade, vignette and sunlight per level
  art.stage                   the 2.5D view: which animated 3D model plays each character, which 3D model each prop is
  art.camera                  the 2.5D camera: angle, distance, field of view, how it follows
  art.animation               how each character moves: which clip for walk/attack/shoot/hit/die, speeds, size
  art.<asset_id>              one drawing: tile_*, player, enemy_*, npc_*, item_*, prop_*  create / edit / delete
  release.store_page          the store page text
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from app.agents.gdd.agents import SECTION_AGENTS
from app.agents.runtime import GameBrief

CHANGE_ROUTER = "the Change Router"
ACTIONS = ("edit", "create", "delete")

# Entity families: key prefix → (layer, owner, actions). Everything else is edit-only.
FAMILIES: dict[str, tuple[str, str]] = {
    "world.level:": ("world", "Level Designer"),
    "char.enemy:": ("world", "Enemy Designer"),
    "char.npc:": ("world", "NPC Designer"),
    "code.enemy:": ("code", "Enemy Programmer"),
    "art.": ("art", "Artist"),
}
ART_PREFIXES = ("tile_", "enemy_", "npc_", "item_", "prop_")
SNAKE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")

# Layers run in this order; within a layer, tasks run in parallel.
LAYERS = ("project", "gdd", "plan", "world", "code", "art", "release")


@dataclass(frozen=True)
class Target:
    key: str
    layer: str
    agent: str
    summary: str


def catalog(docs: dict[str, dict[str, Any] | None], project: dict[str, Any] | None = None) -> list[Target]:
    """Every existing part of the game a change can touch."""
    targets: list[Target] = []
    gdd, world, code, art, build = (docs.get(k) for k in ("gdd", "world", "code", "art", "build"))
    if project:
        targets.append(
            Target("project", "project", "Project settings",
                   f"name {project['name']!r}, genre {project['genre']}, engine {project['game_engine']}, "
                   f"platform {project['platform']}, description: {project['description'][:160]}")
        )
    if gdd:
        c = gdd["concept"]
        targets.append(Target("gdd.concept", "gdd", "Concept Agent", f"{c['title']}: {c['pitch']}"))
        s = gdd["sections"]
        notes = {
            "gameplay": "mechanics " + ", ".join(m["name"] for m in s["gameplay"]["mechanics"]),
            "progression": f"win: {s['progression']['win_condition']} lose: {s['progression']['lose_condition']}",
            "narrative": s["narrative"]["story_premise"],
            "art_audio": s["art_audio"]["art_style"],
            "technical": "MVP: " + "; ".join(s["technical"]["mvp_scope"][:4]),
        }
        for agent in SECTION_AGENTS:
            targets.append(Target(f"gdd.{agent.key}", "gdd", agent.agent, notes.get(agent.key, "")[:220]))
    if world:
        levels = world["world"]["levels"]
        targets.append(
            Target("world.plan", "plan", "World Architect",
                   f"{world['world']['structure']}; levels in order: " + ", ".join(f"{l['id']} ({l['name']})" for l in levels))
        )
        for level in levels:
            layout = level["layout"]
            targets.append(
                Target(f"world.level:{level['id']}", "world", "Level Designer",
                       f"{level['name']} (difficulty {level['difficulty']}), {layout['grid_width']}x{layout['grid_height']} "
                       f"tiles, exits to {level['connects_to'] or ['end']}, objectives: {'; '.join(layout['objectives'])}")
            )
        chars = world["characters"]
        p = chars["player"]
        targets.append(
            Target("char.player", "world", "Character Designer",
                   f"{p['name']}: stats {', '.join(f'{s['name']} {s['value']}' for s in p['stats'])}; "
                   f"abilities {', '.join(a['name'] for a in p['abilities'])}")
        )
        for e in chars["enemies"]:
            targets.append(Target(f"char.enemy:{e['id']}", "world", "Enemy Designer",
                                  f"{e['name']}: health {e['health']}, speed {e['speed']}, {e['behavior'][:100]}"))
        for n in chars["npcs"]:
            targets.append(Target(f"char.npc:{n['id']}", "world", "NPC Designer", f"{n['name']}: {n['role']}"))
    if code:
        targets.append(Target("code.player", "code", "Player Programmer", "game/player.gd: player stats and abilities"))
        for enemy in (world or {}).get("characters", {}).get("enemies", []):
            targets.append(Target(f"code.enemy:{enemy['id']}", "code", "Enemy Programmer",
                                  f"game/enemies/{enemy['id']}.gd: stats and AI states"))
        targets.append(Target("code.rules", "code", "Rules Programmer", "game/rules.gd: objectives, win/lose, timers, night"))
    if art:
        plan = art.get("plan", {})
        targets.append(Target("art.direction", "art", "Art Director",
                              f"style {plan.get('style_name')}: {plan.get('style_summary', '')[:140]} (editing it redraws every asset)"))
        moods = art.get("atmosphere") or []
        targets.append(Target(
            "art.atmosphere", "art", "Atmosphere Director",
            "per level weather/fog/tint/vignette/sun: "
            + ("; ".join(f"{m['level_id']} {m['weather']} fog {m['fog']}" for m in moods) or "defaults (clear, light haze)"),
        ))
        stage = art.get("stage") or {}
        if stage:
            cast = stage.get("cast", {})
            who = [f"player={cast.get('player', {}).get('model', '?')}"]
            who += [f"{k}={v.get('model')}" for k, v in {**cast.get("enemies", {}), **cast.get("npcs", {})}.items()]
            targets.append(Target("art.stage", "art", "Casting Agent", "3D models: " + ", ".join(who)[:240]))
            cam = stage.get("camera") or {}
            targets.append(Target("art.camera", "art", "Animation Director",
                                  f"pitch {cam.get('pitch', 42)} deg, distance {cam.get('distance', 11)} m, fov {cam.get('fov', 38)}, "
                                  f"lead {cam.get('lead', 1.2)} m, follow {cam.get('follow', 5)}"))
            moves = stage.get("moves") or {}
            targets.append(Target("art.animation", "art", "Animation Director",
                                  "moves: " + "; ".join(f"{k}: walk {v.get('walk')} x{v.get('walk_speed')}, attack {v.get('attack')}, size {v.get('size')}"
                                                        for k, v in moves.items())[:240] or "defaults"))
        for asset in art.get("assets", []):
            painted = " (painted)" if asset.get("webp") else ""
            targets.append(Target(f"art.{asset['id']}", "art", "Artist", f"{asset['kind']}: {asset['name']}{painted}"))
    if build:
        targets.append(Target("release.store_page", "release", "Game Builder", f"store page: {build['store_page']['title']}"))
    return targets


def family(key: str) -> tuple[str, str] | None:
    for prefix, info in FAMILIES.items():
        if key.startswith(prefix):
            return info
    return None


def describe(key: str, existing: dict[str, Target]) -> tuple[str, str]:
    """(layer, owner) for any key, including ones that don't exist yet."""
    if key in existing:
        return existing[key].layer, existing[key].agent
    info = family(key)
    return info if info else ("gdd", "Agent")


class ChangeTask(BaseModel):
    target: str = Field(description="a target key")
    action: str = Field(description="edit, create or delete")
    instruction: str = Field(description="exactly what to change; for create, describe the new thing fully")


class ChangePlan(BaseModel):
    understood: bool = Field(description="false only if the request is too vague to act on")
    summary: str = Field(description="1-2 sentences for the user: what will change")
    question: str = Field(description="if not understood: what to ask the user; else empty")
    tasks: list[ChangeTask] = Field(max_length=30)


RULES = """RULES
- Include every part that must change so the game stays consistent. Design and code both hold numbers:
  player stats and abilities live in char.player AND code.player; enemy stats and behaviour in
  char.enemy:<id> AND code.enemy:<id>; objectives, win/lose conditions and timers in code.rules (and the
  levels' objectives). A new enemy needs char.enemy:<id> (create) and, where it should appear, edits to
  the levels that place it; a new item appears by editing a level (placements) or an enemy (drops).
- Anything can be created, edited or deleted: levels, enemies, NPCs, enemy scripts and art. The player,
  the GDD sections, the world plan, the rules and the store page can be edited. Renaming something that
  has an id = create the new one + delete the old one (and edit whatever referred to it).
- New ids are snake_case. Art ids: tile_<zone_type>, player, enemy_<id>, npc_<id>, item_<name>, prop_<name>.
- You don't need to delete placements, scripts or art of a deleted enemy or NPC, or fix exits into a deleted
  level, or draw art for new things: that happens automatically. Do list everything else.
- A change to the look of the whole game is art.direction (edit); of one thing, art.<asset_id>; weather, fog,
  mood and colour of levels is art.atmosphere; which 3D model plays a character or stands in for a prop in the
  2.5D view is art.stage; the 3D camera is art.camera; how characters move and animate (clips, speed, size,
  facing) is art.animation.
- Weapons: giving a character a new weapon or attack means char.player (or char.enemy:<id>) gets the ability,
  code.player (or code.enemy:<id>) performs it, and art.animation makes them visibly hold it (weapon).
- Day and night are game rules: whether a level starts at night, when night falls or ends, is code.rules
  (set_night). art.atmosphere only sets how weather, fog and light look; it can't make it day or night.
- Which model plays a character (e.g. "make the player a knight") is art.stage; don't also repaint 2D art or
  rewrite the design document for a look change unless the request asks for that.
- Don't touch parts the request doesn't need. Each instruction must stand on its own: the agent sees only
  its own part, so include names, numbers and the reason when useful."""


def plan_prompt(brief: GameBrief, request: str, targets: list[Target], revert: dict[str, Any] | None = None) -> str:
    listing = "\n".join(f"- {t.key} [{t.agent}]: {t.summary}" for t in targets)
    ask = f"THE DESIGNER'S REQUEST\n\"{request}\""
    if revert:
        ask = (
            "THE DESIGNER WANTS TO UNDO AN EARLIER CHANGE\n"
            f"Earlier request: \"{revert['request']}\"\nWhat it did:\n"
            + "\n".join(f"- {t['action']} {t['target']}: {t['instruction']}" for t in revert["tasks"])
            + "\nPlan the reverse of those effects on the game as it is now, keeping every later change."
        )
    return (
        f"GAME\n{brief.render()}\n\n{ask}\n\n"
        f"PARTS OF THE GAME THAT EXIST NOW (target key [owner]: what it holds)\n{listing}\n\n"
        f"YOUR TASK\nPlan this change as tasks with an action each (edit, create, delete).\n{RULES}"
    )


def plan_check(targets: list[Target]) -> Callable[[ChangePlan], str | None]:
    existing = {t.key: t for t in targets}

    def check(plan: ChangePlan) -> str | None:
        problems = []
        for task in plan.tasks:
            key, action = task.target, task.action
            if action not in ACTIONS:
                problems.append(f"{key}: action must be edit, create or delete")
                continue
            fam = family(key)
            if action in ("create", "delete") and fam is None:
                problems.append(f"{key} can only be edited")
                continue
            if action in ("edit", "delete") and key not in existing:
                problems.append(f"{key} doesn't exist (create it, or use one of the listed keys)")
            if action == "create":
                if key in existing:
                    problems.append(f"{key} already exists; edit it instead")
                new_id = key.split(":", 1)[1] if ":" in key else key.split(".", 1)[-1]
                if not SNAKE.match(new_id):
                    problems.append(f"{key}: new ids are snake_case")
                if key.startswith("art.") and not (new_id == "player" or new_id.startswith(ART_PREFIXES)):
                    problems.append(f"{key}: art ids start with {', '.join(ART_PREFIXES)}")
            if action == "delete" and key == "char.player":
                problems.append("the player can't be deleted")
        if plan.understood and not plan.tasks:
            problems.append("an understood request needs at least one task")
        keys = [t.target for t in plan.tasks]
        dupes = sorted({k for k in keys if keys.count(k) > 1})
        if dupes:
            problems.append(f"merge the instructions for {dupes} into one task each")
        return "; ".join(problems[:8]) or None

    return check


def change_suffix(request: str, instruction: str, current: Any) -> str:
    """Appended to an agent's normal prompt: the change to make and the version to change."""
    if current is None:
        return (
            f"\n\nCHANGE REQUEST\nThe game's designer asked: \"{request}\"\n"
            f"Create this new part: {instruction}\nMake it fit the rest of the game."
        )
    text = current if isinstance(current, str) else json.dumps(current, indent=1, ensure_ascii=False)
    return (
        f"\n\nCHANGE REQUEST\nThe game's designer asked: \"{request}\"\n"
        f"Your part of this change: {instruction}\n"
        f"The current version:\n{text}\n"
        "Return the full updated version. Change only what this request needs and keep everything else exactly as it is."
    )
