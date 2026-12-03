"""Prompts and checks for the code agents.

Each agent writes one GDScript file against a small, documented helper API from
the project's base classes, so it only has to compose known functions.
"""

import json
import re
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from app.agents.code.lint import lint_gdscript, state_function
from app.agents.code.project import items_in_level
from app.agents.runtime import GameBrief

PLAYER_PROGRAMMER = "the Player Programmer"
ENEMY_PROGRAMMER = "an Enemy Programmer"
RULES_PROGRAMMER = "the Rules Programmer"

PLAYER_BASE = "res://core/player_base.gd"
ENEMY_BASE = "res://core/enemy_base.gd"
RULES_BASE = "res://core/rules_base.gd"

# States that the base class handles itself (die() runs on 0 health).
SKIPPED_STATES = {"dead", "death", "die", "dying"}


class ScriptFile(BaseModel):
    code: str = Field(description="the complete GDScript file, with \\n line breaks and 4-space indentation")
    notes: str = Field(description="one sentence on how the script maps the design to code")


GODOT_RULES = """GODOT 4 GDSCRIPT RULES
- First line exactly as given (extends "res://core/...").
- Godot 4 syntax only: @onready, await, randf_range(), deg_to_rad(), Time.get_ticks_msec(). No yield, no KinematicBody2D.
- Indent with 4 spaces. Type hints are optional; keep code simple.
- Only call functions listed in the API below or built into GDScript (min, max, randf, abs, clamp...).
- No class_name, no get_node()/$ paths, no preload except res://core/ files, no new scenes.
- Never write a function that the API says is handled for you.
- Never override take_damage, die, _ready, _physics_process or _draw: the framework animates and draws through them."""

PLAYER_API = """PLAYER API (your script extends it)
Variables to set in _setup(): max_health, max_stamina, stamina_regen (per sec), move_speed (tiles/sec), sprint_multiplier, color (Color)
Readable: health, stamina, facing (Vector2), light_on, global_position
Register:  add_ability(id: String, cooldown_seconds: float, stamina_cost: float)  -- call once per ability in _setup()
Implement: func _use_ability(id: String) -> void  -- use `match id:` with one branch per ability id
Helpers you can call inside _use_ability:
  melee_attack(damage: float, range_tiles := 1.5, arc_degrees := 120.0) -> int
  shoot(damage: float, speed_tiles := 12.0, ammo_item := "") -> bool       # uses one ammo_item if given; it lands and can be picked up again
  area_attack(damage: float, radius_tiles := 2.0) -> int
  dash(distance_tiles := 3.0)
  jump(height_tiles := 1.0, duration := 0.55, dodge := true) -> bool        # an arc in the air; with dodge, attacks miss
Readable while jumping: airborne (bool), air (height in tiles)
  heal(amount: float, item := "") -> bool                                    # uses one item if given
  place_block(item := "", block_health := 60.0) -> bool                      # builds a barricade in front
  toggle_light()
  GameState.say(text: String)   GameState.item_count(item) -> int   GameState.use_item(item, amount := 1) -> bool
Handled for you: movement, sprint, input, cooldowns, stamina costs, taking damage, dying, drawing."""

PLAYER_EXAMPLE = '''EXAMPLE (for a different game)
extends "res://core/player_base.gd"


func _setup() -> void:
    max_health = 80.0
    move_speed = 5.0
    add_ability("slash", 0.4, 5.0)
    add_ability("fireball", 2.0, 20.0)


func _use_ability(id: String) -> void:
    match id:
        "slash":
            melee_attack(12.0, 1.5)
        "fireball":
            shoot(25.0, 10.0)
'''

ENEMY_API = """ENEMY API (your script extends it)
Variables to set in _setup(): max_health, move_speed (tiles/sec), damage, attack_range (tiles), attack_cooldown (sec),
  sight_range (tiles), size (radius in tiles, 0.25-0.6), color (Color), drops (Array of item names), state (first state name)
Readable: health, state, state_time (seconds in current state), GameState.is_night
State machine: write one function per AI state: func _state_<name>(delta: float) -> void
  switch with change_state("<name>"). The base calls the current state's function every physics frame.
Helpers you can call:
  can_see_player(range_tiles := -1.0) -> bool    distance_to_player() -> float (tiles)    in_attack_range() -> bool
  chase_player(speed_multiplier := 1.0)    flee_from_player(speed_multiplier := 1.0)    wander(speed_multiplier := 0.5)
  patrol(speed_multiplier := 0.5)    return_home(speed_multiplier := 0.8)    stop()    leap_at_player(distance_tiles := 3.0)
  attack_player(amount := -1.0) -> bool     # uses `damage` when amount < 0; respects attack_cooldown and range
  shoot_at_player(amount := -1.0, speed_tiles := 8.0) -> bool
  summon(other_enemy_id: String, count := 1)
Handled for you: taking damage, dying, dropping items, health bar, drawing. Do not write a state for death."""

ENEMY_EXAMPLE = '''EXAMPLE (for a different game)
extends "res://core/enemy_base.gd"


func _setup() -> void:
    max_health = 40.0
    move_speed = 1.8
    damage = 6.0
    sight_range = 6.0
    drops = ["bone"]
    state = "patrol"


func _state_patrol(_delta: float) -> void:
    patrol()
    if can_see_player():
        change_state("chase")


func _state_chase(_delta: float) -> void:
    chase_player()
    if in_attack_range():
        change_state("attack")
    elif not can_see_player(sight_range * 1.5):
        change_state("patrol")


func _state_attack(_delta: float) -> void:
    stop()
    attack_player()
    if not in_attack_range():
        change_state("chase")
'''

RULES_API = """RULES API (your script extends it)
Variables: level_id (current level id), elapsed (seconds since level start)
Hooks to override (all optional except on_level_started):
  func on_level_started(level_id: String) -> void
  func on_item_collected(item: String, amount: int) -> void
  func on_enemy_killed(enemy_id: String) -> void
  func on_objective_reached(objective: String) -> void     # objective markers placed in the level
  func on_zone_entered(zone_id: String, zone_type: String) -> void
  func on_npc_talked(npc_id: String) -> void
  func can_exit(target: String) -> bool                     # return false to block an exit
  func update(delta: float) -> void                         # every frame
Helpers you can call:
  win(text)   lose(text)   say(text)   set_objectives(texts: Array)   complete_objective(text)   all_objectives_done() -> bool
  item_count(item) -> int   give_item(item, amount := 1)   take_item(item, amount := 1) -> bool
  set_night(night: bool)   is_night() -> bool   enemies_alive() -> int   spawn_enemy_near_player(enemy_id, distance_tiles := 6.0)
Handled for you: each level's objectives list is shown from the level data (override with set_objectives),
  exits move to the next level, the last exit wins the game, the player losing all health loses the game.
Play fair: objectives complete only when the player actually does them (in the hook for that event). Never call
  the on_* hooks yourself, never complete objectives or defeat bosses in can_exit or update just to let the
  player leave, and only give items in update once (behind a flag), never every frame."""

RULES_EXAMPLE = '''EXAMPLE (for a different game)
extends "res://core/rules_base.gd"

var gems_needed := 3


func on_level_started(_level_id: String) -> void:
    say("Collect 3 gems to open the gate.")


func on_item_collected(item: String, _amount: int) -> void:
    if item == "gem" and item_count("gem") >= gems_needed:
        complete_objective("Collect gems")
        say("The gate is open!")


func can_exit(_target: String) -> bool:
    if item_count("gem") < gems_needed:
        say("The gate is locked. Find more gems.")
        return false
    return true
'''


def _json(data: Any) -> str:
    return json.dumps(data, indent=1, ensure_ascii=False)


def _revision(previous: ScriptFile | None, feedback: list[str] | None) -> str:
    if previous is None or not feedback:
        return ""
    problems = "\n".join(f"- {f}" for f in feedback)
    return (
        "\n\nFIX THIS SCRIPT\nRunning the game in Godot found these problems with your script:\n"
        f"{problems}\nYour previous script:\n{previous.code}\n"
        "Return the full corrected script. Change only what is needed to fix these problems."
    )


_ITEM_CALL = re.compile(
    r"\b(?:shoot|heal|place_block|use_item|item_count|take_item|give_item)\s*\([^)]*?\"([A-Za-z0-9_ ]+)\""
)


def _unknown_items(code: str, items: list[str]) -> list[str]:
    known = set(items)
    return sorted({m for m in _ITEM_CALL.findall(code) if m not in known})


# ---------- Player ----------

def player_prompt(
    brief: GameBrief, player: dict, items: list[str], previous: ScriptFile | None = None, feedback: list[str] | None = None
) -> str:
    return (
        f"GAME\n{brief.render()}\n\n"
        f"PLAYER CHARACTER DESIGN\n{_json(player)}\n\n"
        f"ITEMS THAT EXIST IN THE GAME (use these exact names): {items or 'none'}\n\n"
        f"{GODOT_RULES}\n\n{PLAYER_API}\n\n{PLAYER_EXAMPLE}\n"
        "YOUR TASK\nWrite game/player.gd. In _setup(), turn the design's stats into the variables above and call "
        f"add_ability() for every ability id: {[a['id'] for a in player['abilities']]}. "
        "In _use_ability(), implement each ability with the helpers, matching its description as closely as they allow. "
        "If an ability costs an item, pass that item's exact name to the helper."
        + _revision(previous, feedback)
    )


def player_check(player: dict, items: list[str]) -> Callable[[ScriptFile], str | None]:
    def check(script: ScriptFile) -> str | None:
        problems = lint_gdscript(script.code, PLAYER_BASE, ["_setup", "_use_ability"])
        for ability in player["abilities"]:
            if f'"{ability["id"]}"' not in script.code:
                problems.append(f'handle ability "{ability["id"]}" (add_ability in _setup and a branch in _use_ability)')
        for item in _unknown_items(script.code, items):
            problems.append(f'item "{item}" does not exist; use one of {items}')
        return "; ".join(problems[:8]) or None

    return check


# ---------- Enemies ----------

def enemy_states(enemy: dict) -> list[str]:
    states = [s for s in enemy["ai_states"] if s.lower().strip() not in SKIPPED_STATES]
    return states or ["idle", "chase"]


def enemy_prompt(
    brief: GameBrief,
    enemy: dict,
    other_enemies: list[str],
    items: list[str],
    previous: ScriptFile | None = None,
    feedback: list[str] | None = None,
) -> str:
    states = enemy_states(enemy)
    functions = [state_function(s) for s in states]
    first = functions[0].removeprefix("_state_")
    return (
        f"GAME\n{brief.render()}\n\n"
        f"ENEMY DESIGN\n{_json(enemy)}\n\n"
        f"OTHER ENEMY IDS (for summon): {other_enemies or 'none'}\n"
        f"ITEMS THAT EXIST IN THE GAME (for drops): {items or 'none'}\n\n"
        f"{GODOT_RULES}\n\n{ENEMY_API}\n\n{ENEMY_EXAMPLE}\n"
        f"YOUR TASK\nWrite game/enemies/{enemy['id']}.gd for this enemy. In _setup(), use the design's numbers "
        f"(health {enemy['health']}, speed {enemy['speed']}) and set state = \"{first}\". "
        f"Write exactly these state functions: {', '.join(f + '(delta)' for f in functions)}, "
        "with transitions that follow the design's behavior. Use its strongest attack's damage for `damage`."
        + _revision(previous, feedback)
    )


def enemy_check(enemy: dict, items: list[str]) -> Callable[[ScriptFile], str | None]:
    functions = [state_function(s) for s in enemy_states(enemy)]

    def check(script: ScriptFile) -> str | None:
        problems = lint_gdscript(script.code, ENEMY_BASE, ["_setup", *functions])
        transitions = set(re.findall(r'change_state\(\s*"([^"]+)"\s*\)', script.code))
        valid = {f.removeprefix("_state_") for f in functions}
        for target in sorted(transitions - valid):
            problems.append(f'change_state("{target}") has no _state_{target}() function; use one of {sorted(valid)}')
        drops = re.findall(r"drops\s*=\s*\[([^\]]*)\]", script.code)
        for name in re.findall(r'"([^"]+)"', drops[0] if drops else ""):
            if name not in items:
                problems.append(f'drop "{name}" does not exist; use one of {items}')
        return "; ".join(problems[:8]) or None

    return check


# ---------- Rules ----------

def rules_prompt(
    brief: GameBrief,
    gdd: dict,
    world: dict,
    items: list[str],
    previous: ScriptFile | None = None,
    feedback: list[str] | None = None,
) -> str:
    progression = gdd["sections"]["progression"]
    levels = [
        {
            "id": level["id"],
            "name": level["name"],
            "objectives": level["layout"]["objectives"],
            "objective_markers": [p["ref"] for p in level["layout"]["placements"] if p["kind"] == "objective"],
            "exits_to": [p["ref"] for p in level["layout"]["placements"] if p["kind"] == "exit"],
            "items_available": items_in_level(level, world),
        }
        for level in world["world"]["levels"]
    ]
    return (
        f"GAME\n{brief.render()}\n\n"
        f"WIN / LOSE AND PROGRESSION (from the design document)\n{_json({k: progression[k] for k in ('session_structure', 'win_condition', 'lose_condition', 'economy')})}\n\n"
        f"LEVELS\n{_json(levels)}\n\n"
        f"ENEMY IDS: {[e['id'] for e in world['characters']['enemies']]}\n"
        f"NPC IDS: {[n['id'] for n in world['characters']['npcs']]}\n"
        f"ITEMS (exact names): {items or 'none'}\n\n"
        f"{GODOT_RULES}\n\n{RULES_API}\n\n{RULES_EXAMPLE}\n"
        "YOUR TASK\nWrite game/rules.gd. Use level_id to apply each level's own objectives: complete objectives "
        "when their markers are reached, items are collected or enemies are killed, block exits until a level's "
        "objectives are done, and add the design's win/lose conditions where they fit (e.g. a night timer). "
        "Keep it achievable: a player must be able to finish every level. Kreator play-tests every level "
        "automatically: it collects every item, reaches every objective marker, enters every zone, talks to every "
        "NPC, kills every enemy and lets 20 minutes pass. After that, every objective must be complete and "
        "can_exit() must return true. If you use set_objectives(), only list objectives your hooks complete. "
        "Never require more of an item than items_available says the level holds (pickups count fully, "
        "enemy drops only if every enemy is killed); if a design objective asks for more, lower the number. "
        "If something must happen at night, call set_night(true) yourself (e.g. after some elapsed time)."
        + _revision(previous, feedback)
    )


def rules_check(world: dict, items: list[str]) -> Callable[[ScriptFile], str | None]:
    levels = world["world"]["levels"]
    known = {
        "item": items,
        "enemy_id": [e["id"] for e in world["characters"]["enemies"]],
        "objective": sorted({p["ref"] for l in levels for p in l["layout"]["placements"] if p["kind"] == "objective"}),
        "level_id": [l["id"] for l in levels],
        "npc_id": [n["id"] for n in world["characters"]["npcs"]],
    }

    def check(script: ScriptFile) -> str | None:
        problems = lint_gdscript(script.code, RULES_BASE, ["on_level_started"])
        for item in _unknown_items(script.code, items):
            problems.append(f'item "{item}" does not exist; use one of {items}')
        # Comparisons like `if item == "medkit"` only work with names that exist in the game.
        for variable, names in known.items():
            for value in sorted(set(re.findall(rf'\b{variable}\s*==\s*"([^"]+)"', script.code))):
                if value not in names:
                    problems.append(f'{variable} is never "{value}"; it is one of {names or "nothing"}')
        return "; ".join(problems[:8]) or None

    return check
