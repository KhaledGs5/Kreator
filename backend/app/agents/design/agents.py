"""Prompts and cross-document checks for the world-building and character agents.

Every prompt gets only the slice of the GDD its agent needs, which keeps requests
small enough for free-tier token limits.
"""

import json
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from app.agents.design.schemas import (
    LEVEL_COUNT,
    CharacterRoster,
    EnemyRoster,
    LevelOutline,
    LevelSpec,
    NpcRoster,
    PlayerCharacter,
    WorldPlan,
)
from app.agents.runtime import GameBrief

WORLD_ARCHITECT = "the World Architect"
CHARACTER_LEAD = "the Character Lead"
LEVEL_DESIGNER = "a Level Designer"
PLAYER_DESIGNER = "the Character Designer"
ENEMY_DESIGNER = "the Enemy Designer"
NPC_DESIGNER = "the NPC Designer"
CRITIC = "the Critic Agent"


def _json(data: Any) -> str:
    if isinstance(data, BaseModel):
        data = data.model_dump()
    return json.dumps(data, indent=1, ensure_ascii=False)


def gdd_digest(gdd: dict[str, Any], *paths: str) -> str:
    """Pick parts of the GDD, e.g. gdd_digest(gdd, "concept", "sections.gameplay.mechanics")."""
    picked: dict[str, Any] = {}
    for path in paths:
        node: Any = gdd
        for part in path.split("."):
            node = node.get(part, {}) if isinstance(node, dict) else {}
        picked[path.split(".")[-1]] = node
    return _json(picked)


def _header(brief: GameBrief, gdd: dict[str, Any], *paths: str) -> str:
    return f"GAME REQUEST\n{brief.render()}\n\nFROM THE GAME DESIGN DOCUMENT\n{gdd_digest(gdd, 'concept', *paths)}"


def _revision(previous: BaseModel | None, feedback: list[str] | None) -> str:
    if previous is None or not feedback:
        return ""
    notes = "\n".join(f"- {f}" for f in feedback)
    return (
        f"\n\nREVISION\nA reviewer flagged these problems in your previous draft:\n{notes}\n"
        f"Previous draft:\n{_json(previous)}\nFix the problems and keep everything else that was good."
    )


# ---------- Planning ----------


def world_plan_prompt(brief: GameBrief, gdd: dict[str, Any]) -> str:
    return (
        _header(
            brief,
            gdd,
            "sections.gameplay.core_loop",
            "sections.progression.session_structure",
            "sections.progression.difficulty_curve",
            "sections.narrative.locations",
            "sections.technical.mvp_scope",
        )
        + f"\n\nYOUR TASK\nPlan the world for the first playable version: exactly {LEVEL_COUNT} levels that "
        "build on each other, from the GDD locations. Difficulty must rise from level to level. "
        "Give each level a snake_case id; connects_to may only use those ids."
    )


def roster_prompt(brief: GameBrief, gdd: dict[str, Any]) -> str:
    return (
        _header(
            brief,
            gdd,
            "sections.gameplay.player_abilities",
            "sections.narrative.key_characters",
            "sections.narrative.enemies",
        )
        + "\n\nYOUR TASK\nDefine the cast: the player character, 2 to 6 enemy types and 0 to 4 NPCs. "
        "Reuse the characters and enemies named in the GDD. Give each a unique snake_case id."
    )


# ---------- Level designers ----------


def level_prompt(
    brief: GameBrief,
    gdd: dict[str, Any],
    plan: WorldPlan,
    outline: LevelOutline,
    roster: CharacterRoster,
    previous: LevelSpec | None = None,
    feedback: list[str] | None = None,
) -> str:
    enemy_ids = [e.id for e in roster.enemies]
    npc_ids = [n.id for n in roster.npcs]
    exits = outline.connects_to + ["end"]
    return (
        _header(brief, gdd, "sections.gameplay.mechanics", "sections.art_audio.art_style")
        + f"\n\nWORLD PLAN\n{_json(plan)}"
        + f"\n\nYOUR LEVEL\n{_json(outline)}"
        + "\n\nYOUR TASK\nLay out this level on a tile grid. (0,0) is the top-left tile; x grows right, y grows down. "
        "Zones are rectangles (x, y, w, h) that must stay inside the grid. "
        f"Use id '{outline.id}'. Place exactly one player_spawn. "
        f"enemy_spawn ref must be one of {enemy_ids}. "
        f"npc ref must be one of {npc_ids or 'nothing (this game has no NPCs, so do not place any)'}. "
        f"exit ref must be one of {exits}. "
        "Spread enemies and items so the level matches its difficulty and purpose."
        + _revision(previous, feedback)
    )


def level_check(outline: LevelOutline, roster: CharacterRoster) -> Callable[[LevelSpec], str | None]:
    enemy_ids = {e.id for e in roster.enemies}
    npc_ids = {n.id for n in roster.npcs}
    exits = {*outline.connects_to, "end"}

    def check(spec: LevelSpec) -> str | None:
        problems = []
        if spec.id != outline.id:
            problems.append(f"id must be '{outline.id}', not '{spec.id}'")
        for p in spec.placements:
            if p.kind == "enemy_spawn" and p.ref not in enemy_ids:
                problems.append(f"enemy_spawn ref '{p.ref}' is not one of {sorted(enemy_ids)}")
            elif p.kind == "npc" and p.ref not in npc_ids:
                problems.append(f"npc ref '{p.ref}' is not one of {sorted(npc_ids) or 'none (remove it)'}")
            elif p.kind == "exit" and p.ref not in exits:
                problems.append(f"exit ref '{p.ref}' is not one of {sorted(exits)}")
        if not any(p.kind == "enemy_spawn" for p in spec.placements):
            problems.append("place at least one enemy_spawn")
        return "; ".join(problems[:6]) or None

    return check


# ---------- Character designers ----------


def player_prompt(
    brief: GameBrief,
    gdd: dict[str, Any],
    roster: CharacterRoster,
    previous: PlayerCharacter | None = None,
    feedback: list[str] | None = None,
) -> str:
    return (
        _header(
            brief,
            gdd,
            "sections.gameplay.controls",
            "sections.gameplay.player_abilities",
            "sections.progression.progression_systems",
            "sections.art_audio.art_style",
        )
        + f"\n\nTHE PLAYER CHARACTER\n{_json(roster.player)}"
        + f"\n\nYOUR TASK\nDesign the playable character with id '{roster.player.id}': stats with numbers, "
        "abilities bound to the GDD controls, starting inventory and the animations the artist must make."
        + _revision(previous, feedback)
    )


def player_check(roster: CharacterRoster) -> Callable[[PlayerCharacter], str | None]:
    def check(player: PlayerCharacter) -> str | None:
        return None if player.id == roster.player.id else f"id must be '{roster.player.id}'"

    return check


def enemies_prompt(
    brief: GameBrief,
    gdd: dict[str, Any],
    roster: CharacterRoster,
    previous: EnemyRoster | None = None,
    feedback: list[str] | None = None,
) -> str:
    return (
        _header(
            brief,
            gdd,
            "sections.narrative.enemies",
            "sections.progression.difficulty_curve",
            "sections.art_audio.art_style",
        )
        + f"\n\nENEMY ROSTER\n{_json([e.model_dump() for e in roster.enemies])}"
        + f"\n\nYOUR TASK\nDesign every enemy in the roster, using exactly these ids: {[e.id for e in roster.enemies]}. "
        "Give balanced numbers: weaker enemies have less health and damage, bosses much more. "
        "AI states should be simple enough to build as a state machine."
        + _revision(previous, feedback)
    )


def enemies_check(roster: CharacterRoster) -> Callable[[EnemyRoster], str | None]:
    expected = {e.id for e in roster.enemies}

    def check(value: EnemyRoster) -> str | None:
        got = [e.id for e in value.enemies]
        if sorted(got) != sorted(expected):
            return f"enemies must be exactly the ids {sorted(expected)} once each, got {got}"
        return None

    return check


def npcs_prompt(
    brief: GameBrief,
    gdd: dict[str, Any],
    roster: CharacterRoster,
    previous: NpcRoster | None = None,
    feedback: list[str] | None = None,
) -> str:
    return (
        _header(brief, gdd, "sections.narrative.story_premise", "sections.narrative.key_characters", "sections.narrative.tone")
        + f"\n\nNPC ROSTER\n{_json([n.model_dump() for n in roster.npcs])}"
        + f"\n\nYOUR TASK\nDesign every NPC in the roster, using exactly these ids: {[n.id for n in roster.npcs]}. "
        "Write dialogue in the game's tone and say how the player interacts with each."
        + _revision(previous, feedback)
    )


def npcs_check(roster: CharacterRoster) -> Callable[[NpcRoster], str | None]:
    expected = {n.id for n in roster.npcs}

    def check(value: NpcRoster) -> str | None:
        got = [n.id for n in value.npcs]
        if sorted(got) != sorted(expected):
            return f"npcs must be exactly the ids {sorted(expected)} once each, got {got}"
        return None

    return check


# ---------- Critic ----------


def level_summary(spec: LevelSpec) -> dict[str, Any]:
    """A coordinate-free summary, so the critic's prompt stays small."""
    counts: dict[str, dict[str, int]] = {}
    for p in spec.placements:
        counts.setdefault(p.kind, {}).setdefault(p.ref, 0)
        counts[p.kind][p.ref] += 1
    return {
        "id": spec.id,
        "name": spec.name,
        "summary": spec.summary,
        "grid": f"{spec.grid_width}x{spec.grid_height}",
        "zones": [f"{z.name} ({z.type})" for z in spec.zones],
        "placements": counts,
        "objectives": spec.objectives,
        "pacing": spec.pacing,
    }


def player_summary(player: PlayerCharacter) -> dict[str, Any]:
    return {
        "id": player.id,
        "stats": {s.name: s.value for s in player.stats},
        "abilities": [f"{a.name} [{a.input}] cooldown {a.cooldown_seconds}s, cost {a.cost}" for a in player.abilities],
    }


def enemies_summary(enemies: EnemyRoster) -> list[dict[str, Any]]:
    return [
        {
            "id": e.id,
            "health": e.health,
            "speed": e.speed,
            "max_damage": max((a.damage for a in e.attacks), default=0),
            "behavior": e.behavior,
        }
        for e in enemies.enemies
    ]


def review_prompt(
    brief: GameBrief,
    gdd: dict[str, Any],
    plan: WorldPlan,
    levels: dict[str, LevelSpec],
    player: PlayerCharacter,
    enemies: EnemyRoster,
    npcs: NpcRoster,
) -> str:
    targets = [*levels.keys(), "player", "enemies", "npcs"]
    return (
        _header(brief, gdd, "sections.gameplay.core_loop", "sections.gameplay.controls", "sections.progression.difficulty_curve")
        + f"\n\nWORLD PLAN\n{_json(plan)}"
        + f"\n\nLEVELS (designed separately)\n{_json([level_summary(s) for s in levels.values()])}"
        + f"\n\nPLAYER\n{_json(player_summary(player))}"
        + f"\n\nENEMIES\n{_json(enemies_summary(enemies))}"
        + f"\n\nNPCS\n{_json([{'id': n.id, 'role': n.role, 'interactions': n.interactions} for n in npcs.npcs])}"
        + "\n\nYOUR TASK\nReview the world and characters as one design. Look for: difficulty that doesn't rise "
        "across levels, enemies that are too strong or weak for where they're placed, player abilities that don't "
        "match the GDD controls or mechanics, levels that don't support their objectives or the core loop, and "
        "NPCs that the story needs but no level places. Report at most 6 real issues. "
        f"Each issue's target must be one of: {', '.join(targets)}. If the design is consistent, return no issues."
    )

