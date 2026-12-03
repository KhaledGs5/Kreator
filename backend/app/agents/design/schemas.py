"""Output shapes for the world-building and character agents.

Levels are described as rectangles and points on a tile grid: numbers small models
get right, that we can validate, draw as a map, and later turn into engine scenes.
"""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

def snake_id():
    return Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=40, description="snake_case id, e.g. old_town")

ZoneType = Literal["building", "street", "open", "safe_zone", "hazard", "water", "wall", "objective"]
ZONE_TYPES = "building, street, open, safe_zone, hazard, water, wall, objective"

PlacementKind = Literal["player_spawn", "enemy_spawn", "npc", "item", "resource", "objective", "exit"]
PLACEMENT_KINDS = "player_spawn, enemy_spawn, npc, item, resource, objective, exit"

LEVEL_COUNT = 3


def _duplicates(ids: list[str]) -> list[str]:
    return sorted({i for i in ids if ids.count(i) > 1})


# ---------- Planning agents ----------


class LevelOutline(BaseModel):
    id: str = snake_id()
    name: str
    purpose: str = Field(description="what this level teaches or tests")
    theme: str = Field(description="look and mood of the area")
    difficulty: int = Field(ge=1, le=5, description="1 (easy) to 5 (hardest)")
    unlock: str = Field(description="how the player reaches this level")
    connects_to: list[str] = Field(max_length=3, description="id of another level in this plan")
    key_features: list[str] = Field(min_length=2, max_length=4, description="memorable feature of the level")


class WorldPlan(BaseModel):
    world_structure: str = Field(description="how areas connect, e.g. linear chain, hub with branches, open map")
    navigation: str = Field(description="how the player moves between levels")
    # New games start with LEVEL_COUNT levels (the prompt asks for that); changes may add or remove levels.
    levels: list[LevelOutline] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def _consistent_ids(self) -> "WorldPlan":
        ids = [level.id for level in self.levels]
        if dupes := _duplicates(ids):
            raise ValueError(f"level ids must be unique, repeated: {dupes}")
        for level in self.levels:
            unknown = [c for c in level.connects_to if c not in ids]
            if unknown:
                raise ValueError(f"level {level.id} connects_to unknown level ids {unknown}; use only {ids}")
        return self


class RosterEntry(BaseModel):
    id: str = snake_id()
    name: str
    concept: str = Field(description="one sentence: who or what this is")


class CharacterRoster(BaseModel):
    player: RosterEntry
    enemies: list[RosterEntry] = Field(min_length=2, max_length=6)
    npcs: list[RosterEntry] = Field(max_length=4, description="friendly or neutral character")

    @model_validator(mode="after")
    def _unique_ids(self) -> "CharacterRoster":
        ids = [self.player.id, *(e.id for e in self.enemies), *(n.id for n in self.npcs)]
        if dupes := _duplicates(ids):
            raise ValueError(f"character ids must be unique, repeated: {dupes}")
        return self


# ---------- Level designer ----------


class Zone(BaseModel):
    id: str = snake_id()
    name: str
    type: ZoneType = Field(description=f"one of: {ZONE_TYPES}")
    x: int = Field(ge=0, description="left tile column")
    y: int = Field(ge=0, description="top tile row")
    w: int = Field(ge=1, description="width in tiles")
    h: int = Field(ge=1, description="height in tiles")


class Placement(BaseModel):
    kind: PlacementKind = Field(description=f"one of: {PLACEMENT_KINDS}")
    ref: str = Field(description="enemy id, npc id, item or resource name, objective name, or target level id for exits")
    x: int = Field(ge=0)
    y: int = Field(ge=0)


class LevelSpec(BaseModel):
    id: str = snake_id()
    name: str
    summary: str = Field(description="2 sentences: what happens in this level")
    grid_width: int = Field(ge=16, le=64, description="map width in tiles, 16-64")
    grid_height: int = Field(ge=12, le=48, description="map height in tiles, 12-48")
    lighting: str = Field(description="time of day and lighting")
    music_mood: str
    zones: list[Zone] = Field(min_length=3, max_length=12)
    placements: list[Placement] = Field(min_length=4, max_length=30)
    objectives: list[str] = Field(min_length=1, max_length=4)
    pacing: str = Field(description="how tension rises and falls while playing the level")

    @model_validator(mode="after")
    def _fits_grid(self) -> "LevelSpec":
        problems = []
        for z in self.zones:
            if z.x + z.w > self.grid_width or z.y + z.h > self.grid_height:
                problems.append(f"zone {z.id} (x={z.x}, y={z.y}, w={z.w}, h={z.h}) goes outside the grid")
        for p in self.placements:
            if p.x >= self.grid_width or p.y >= self.grid_height:
                problems.append(f"{p.kind} '{p.ref}' at ({p.x},{p.y}) is outside the grid")
        spawns = sum(p.kind == "player_spawn" for p in self.placements)
        if spawns != 1:
            problems.append(f"there must be exactly one player_spawn, found {spawns}")
        if problems:
            raise ValueError(
                f"grid is {self.grid_width}x{self.grid_height} (x < {self.grid_width}, y < {self.grid_height}): "
                + "; ".join(problems[:6])
            )
        return self


# ---------- Character designers ----------


class Stat(BaseModel):
    name: str
    value: float
    description: str = Field(description="what it affects, with units")


class Ability(BaseModel):
    id: str = snake_id()
    name: str
    description: str
    input: str = Field(description="control that triggers it, matching the game's controls")
    cooldown_seconds: float = Field(ge=0)
    cost: str = Field(description="resource cost, or 'none'")


class PlayerCharacter(BaseModel):
    id: str = snake_id()
    name: str
    description: str
    appearance: str = Field(description="visual description an artist can draw from")
    stats: list[Stat] = Field(min_length=3, max_length=8)
    abilities: list[Ability] = Field(min_length=2, max_length=6)
    starting_inventory: list[str] = Field(max_length=8)
    animations: list[str] = Field(min_length=3, max_length=12, description="animation name, e.g. idle, walk, attack")


class Attack(BaseModel):
    name: str
    description: str
    damage: int = Field(ge=0)


class EnemySpec(BaseModel):
    id: str = snake_id()
    name: str
    description: str
    appearance: str
    health: int = Field(ge=1)
    speed: float = Field(ge=0, description="tiles per second")
    behavior: str = Field(description="how it acts and reacts")
    ai_states: list[str] = Field(min_length=2, max_length=6, description="state name, e.g. idle, patrol, chase, attack")
    attacks: list[Attack] = Field(min_length=1, max_length=4)
    weaknesses: list[str] = Field(max_length=4)
    drops: list[str] = Field(max_length=4, description="item or resource dropped on defeat")
    animations: list[str] = Field(min_length=2, max_length=10)


class EnemyRoster(BaseModel):
    enemies: list[EnemySpec] = Field(min_length=1, max_length=6)


class NpcSpec(BaseModel):
    id: str = snake_id()
    name: str
    role: str
    appearance: str
    personality: str
    dialogue: list[str] = Field(min_length=2, max_length=5, description="a line this character says")
    interactions: list[str] = Field(min_length=1, max_length=4, description="what the player can do with them")


class NpcRoster(BaseModel):
    npcs: list[NpcSpec] = Field(max_length=4)


# ---------- Critic ----------


class DesignIssue(BaseModel):
    target: str = Field(description="a level id, or player, enemies or npcs")
    problem: str
    fix: str = Field(description="concrete instruction for the designer")


class DesignReview(BaseModel):
    score: int = Field(ge=1, le=10)
    summary: str
    strengths: list[str] = Field(max_length=4)
    issues: list[DesignIssue] = Field(max_length=6)
