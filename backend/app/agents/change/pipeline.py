"""Change requests: a plan by the Change Router, then revisions by the agents that own each part.

plan:   the router maps the request onto targets with an action each (create / edit / delete)
apply:  layer by layer — project → design document → world plan → characters → levels → code → art →
        store page — each owner creates, revises or removes its part with the same prompts and checks
        it used to make it. Code keeps the game consistent around the agents: deleted things lose their
        placements, scripts and art; levels re-route exits into deleted levels; new enemies get scripts and
        new things get art. Then Godot checks the game (with the usual fix loop), screenshots refresh, and
        only a passing result is saved, as new document versions.
"""

import asyncio
import base64
import logging
import uuid
from types import SimpleNamespace
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents.art import agents as ART
from app.agents.art import render
from app.agents.art import stage_agents as SA
from app.agents.art.pipeline import asset_entry, make_units
from app.agents.build.pipeline import GAME_BUILDER, StorePage, store_prompt
from app.agents.change import router as R
from app.agents.code import godot, project
from app.agents.code.agents import ScriptFile
from app.agents.code.pipeline import programmers, repair, save_code, write_script
from app.agents.design import agents as DESIGN
from app.agents.design.schemas import (
    CharacterRoster,
    EnemyRoster,
    LevelOutline,
    LevelSpec,
    NpcRoster,
    PlayerCharacter,
    RosterEntry,
    WorldPlan,
)
from app.agents.gdd import agents as GDD
from app.agents.gdd.schemas import Concept
from app.agents.runtime import GameBrief, Outcome, combine, execute_run, latest_document, llm, run_sync, save_document, tracked
from app.core.config import settings
from app.llm.painter import painter
from app.db import session as db_session
from app.models.change import ChangeRequest
from app.models.project import GameEngine, Platform, Project

logger = logging.getLogger(__name__)

PLAN_TASKS: list[tuple[str, str, str, str]] = [("route", "Plan the change", "Change Router", "plan")]
KINDS = ("gdd", "world", "code", "art", "build")


def current_docs(project_id: uuid.UUID) -> dict[str, Any]:
    return {kind: latest_document(project_id, kind) for kind in KINDS}


def versions(docs: dict[str, Any]) -> dict[str, int]:
    return {kind: doc.version for kind, doc in docs.items() if doc is not None}


def _order(task: dict[str, Any]) -> tuple[int, int]:
    """Run order: by layer; inside a layer the concept, art direction and characters go first."""
    first = task["target"] in ("gdd.concept", "art.direction") or task["target"].startswith("char.")
    return R.LAYERS.index(task["layer"]), 0 if first else 1


def ordered_tasks(plan: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(plan["tasks"], key=_order)


def apply_tasks(plan: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    """The apply run's task list: one per planned change, then the check and the save."""
    verbs = {"create": "New", "edit": "Edit", "delete": "Remove"}
    return [
        (f"t{i}", f"{verbs.get(t['action'], 'Edit')} {t['target']}"[:100], t["agent"], t["layer"])
        for i, t in enumerate(ordered_tasks(plan), start=1)
    ] + [
        ("verify", "Check the changed game", "Godot engine", "verify"),
        ("save", "Save new versions", "Merger", "merge"),
    ]


def _change(**where: Any) -> ChangeRequest:
    with db_session.SessionLocal() as db:
        return db.scalar(select(ChangeRequest).filter_by(**where))


def _update_change(change_id: uuid.UUID, **fields: Any) -> None:
    with db_session.SessionLocal() as db:
        change = db.get(ChangeRequest, change_id)
        for name, value in fields.items():
            setattr(change, name, value)
        db.commit()


def _project_fields(project_id: uuid.UUID) -> dict[str, Any]:
    with db_session.SessionLocal() as db:
        p = db.get(Project, project_id)
        return {"name": p.name, "description": p.description, "genre": p.genre,
                "game_engine": p.game_engine.value, "platform": p.platform.value}


# ---------- Plan ----------


async def _plan_change(run_id: uuid.UUID, project_id: uuid.UUID, brief: GameBrief) -> None:
    change = _change(plan_run_id=run_id)
    try:
        docs = current_docs(project_id)
        targets = R.catalog({k: d.content if d else None for k, d in docs.items()}, _project_fields(project_id))
        existing = {t.key: t for t in targets}
        revert = None
        if change.revert_of:
            original = _change(id=change.revert_of)
            revert = {"request": original.request, "tasks": original.plan["tasks"]}
        plan: R.ChangePlan = (
            await tracked(
                run_id,
                "route",
                lambda: llm(
                    "reasoning", R.CHANGE_ROUTER, R.plan_prompt(brief, change.request, targets, revert), R.ChangePlan,
                    temperature=0.2, check=R.plan_check(targets), max_attempts=8,
                ),
            )
        ).value
        stored = plan.model_dump()
        for task in stored["tasks"]:
            task["layer"], task["agent"] = R.describe(task["target"], existing)
        ready = plan.understood and bool(plan.tasks)
        fields: dict[str, Any] = {"plan": stored, "base_versions": versions(docs), "status": "proposed" if ready else "unclear"}
        if ready and change.auto_apply:
            fields.update(status="queued", queued_action="apply")
        _update_change(change.id, **fields)
    except Exception as error:
        _update_change(change.id, status="failed", error=str(error)[:2000])
        raise


# ---------- Apply ----------


class ProjectSettings(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=10)
    genre: str = Field(min_length=1, max_length=50)
    game_engine: GameEngine
    platform: Platform


def _plan_of(world: dict) -> WorldPlan:
    levels = world["world"]["levels"]
    return WorldPlan(
        world_structure=world["world"]["structure"],
        navigation=world["world"]["navigation"],
        levels=[LevelOutline(**{k: level[k] for k in LevelOutline.model_fields}) for level in levels],
    )


def _roster_of(world: dict) -> CharacterRoster:
    chars = world["characters"]
    entry = lambda c, text: RosterEntry(id=c["id"], name=c["name"], concept=str(text)[:240])  # noqa: E731
    # model_construct: a roster may shrink below the minimum the creation step asks for.
    return CharacterRoster.model_construct(
        player=entry(chars["player"], chars["player"]["description"]),
        enemies=[entry(e, e["description"]) for e in chars["enemies"]],
        npcs=[entry(n, n["role"]) for n in chars["npcs"]],
    )


def _new_entry(entity_id: str, instruction: str) -> RosterEntry:
    return RosterEntry(id=entity_id, name=entity_id.replace("_", " ").title(), concept=instruction[:240])


class Workspace:
    """Working copies of everything; agents change these, and they're saved only if the game passes."""

    def __init__(self, brief: GameBrief, request: str, docs: dict[str, Any], fields: dict[str, Any]):
        self.brief = brief
        self.request = request
        self.docs = docs
        self.fields = dict(fields)
        self.fields_before = dict(fields)
        self.gdd = docs["gdd"].content if docs["gdd"] else None
        self.world = docs["world"].content if docs["world"] else None
        self.art = docs["art"].content if docs["art"] else None
        self.build = docs["build"].content if docs["build"] else None
        code = docs["code"].content if docs["code"] else None
        self.has_code = code is not None
        self.scripts: dict[str, ScriptFile] = (
            {p: ScriptFile(code=code["files"][p], notes=code.get("notes", {}).get(p, "")) for p in code["generated_files"]}
            if code
            else {}
        )
        self.changed: set[str] = set()
        self.auto: list[str] = []  # what code did on its own to keep the game consistent

    def suffix(self, instruction: str, current: Any) -> str:
        return R.change_suffix(self.request, instruction, current)

    async def run(self, task: dict[str, Any]) -> Outcome:
        key, action, text = task["target"], task["action"], task["instruction"]
        if key == "project":
            return await self._project(text)
        if key.startswith("gdd."):
            return await self._gdd(key.split(".", 1)[1], text)
        if key == "world.plan":
            return await self._world_plan(text)
        if key.startswith("world.level:"):
            return await self._level(key.split(":", 1)[1], action, text)
        if key == "char.player":
            return await self._player(text)
        if key.startswith("char.enemy:"):
            return await self._enemy(key.split(":", 1)[1], action, text)
        if key.startswith("char.npc:"):
            return await self._npc(key.split(":", 1)[1], action, text)
        if key.startswith("code."):
            return await self._code(key.split(".", 1)[1], action, text)
        if key == "art.direction":
            return await self._art_direction(text)
        if key == "art.atmosphere":
            return await self._atmosphere(text)
        if key == "art.stage":
            return await self._stage(text)
        if key in ("art.camera", "art.animation"):
            return await self._direction(text)
        if key.startswith("art."):
            return await self._art(key.split(".", 1)[1], action, text)
        if key == "release.store_page":
            return await self._store_page(text)
        raise ValueError(f"Unknown target {key}")

    # --- project and design document ---

    async def _project(self, instruction: str) -> Outcome:
        out = await llm(
            "fast", "the Producer",
            f"GAME\n{self.brief.render()}\n\nYOUR TASK\nUpdate the project settings." + self.suffix(instruction, self.fields),
            ProjectSettings,
        )
        self.fields = {k: (v.value if hasattr(v, "value") else v) for k, v in out.value.model_dump().items()}
        self.changed.add("project")
        return out

    async def _gdd(self, part: str, instruction: str) -> Outcome:
        if part == "concept":
            out = await llm(
                "reasoning", GDD.CONCEPT_AGENT,
                GDD.concept_prompt(self.brief) + self.suffix(instruction, self.gdd["concept"]), Concept,
            )
            self.gdd["concept"] = out.value.model_dump()
            self.gdd["title"] = out.value.title
        else:
            agent = next(a for a in GDD.SECTION_AGENTS if a.key == part)
            concept = Concept.model_validate(self.gdd["concept"])
            out = await llm(
                "fast", agent.agent,
                GDD.section_prompt(self.brief, concept, agent) + self.suffix(instruction, self.gdd["sections"][part]),
                agent.schema,
            )
            self.gdd["sections"][part] = out.value.model_dump()
        self.changed.add("gdd")
        return out

    # --- world ---

    async def _world_plan(self, instruction: str) -> Outcome:
        ids = [l["id"] for l in self.world["world"]["levels"]]

        def same_levels(plan: WorldPlan) -> str | None:
            got = [l.id for l in plan.levels]
            return None if got == ids else f"keep exactly these level ids in this order: {ids} (got {got})"

        out = await llm(
            "reasoning", DESIGN.WORLD_ARCHITECT,
            DESIGN.world_plan_prompt(self.brief, self.gdd) + self.suffix(instruction, _plan_of(self.world).model_dump()),
            WorldPlan, check=same_levels,
        )
        plan: WorldPlan = out.value
        self.world["world"]["structure"], self.world["world"]["navigation"] = plan.world_structure, plan.navigation
        for level, outline in zip(self.world["world"]["levels"], plan.levels):
            level.update(outline.model_dump())
        self.changed.add("world")
        return out

    async def _level(self, level_id: str, action: str, instruction: str) -> Outcome:
        levels = self.world["world"]["levels"]
        if action == "delete":
            if len(levels) <= 1:
                raise RuntimeError("A game needs at least one level.")
            self._remove_level(level_id)
            return Outcome(output={"deleted": level_id})

        roster = _roster_of(self.world)
        if action == "create":
            ids = [l["id"] for l in levels]

            def new_outline(outline: LevelOutline) -> str | None:
                if outline.id != level_id:
                    return f"the id must be '{level_id}'"
                bad = [c for c in outline.connects_to if c not in ids + [level_id]]
                return f"connects_to may only use {ids}" if bad else None

            out = await llm(
                "reasoning", DESIGN.WORLD_ARCHITECT,
                f"GAME\n{self.brief.render()}\n\nFROM THE GAME DESIGN DOCUMENT\n{DESIGN.gdd_digest(self.gdd, 'concept')}\n\n"
                f"WORLD PLAN\n{_plan_of(self.world).model_dump_json(indent=1)}\n\n"
                f"YOUR TASK\nDesign the outline of a new level with id '{level_id}'." + self.suffix(instruction, None),
                LevelOutline, check=new_outline,
            )
            outline: LevelOutline = out.value
            self._insert_level(outline)
            outcomes = [out]
            current = None
        else:
            outline = next(o for o in _plan_of(self.world).levels if o.id == level_id)
            current = next(l for l in levels if l["id"] == level_id)["layout"]
            outcomes = []
        plan = _plan_of(self.world)
        layout = await llm(
            "fast", DESIGN.LEVEL_DESIGNER,
            DESIGN.level_prompt(self.brief, self.gdd, plan, outline, roster) + self.suffix(instruction, current),
            LevelSpec, check=DESIGN.level_check(outline, roster),
        )
        next(l for l in levels if l["id"] == level_id)["layout"] = layout.value.model_dump()
        self.changed.add("world")
        return combine(outcomes + [layout], layout.output)

    def _insert_level(self, outline: LevelOutline) -> None:
        """Append a new level and route the old last level's exit to it."""
        levels = self.world["world"]["levels"]
        last = levels[-1]
        for placement in last["layout"]["placements"]:
            if placement["kind"] == "exit" and placement["ref"] == "end":
                placement["ref"] = outline.id
                self.auto.append(f"{last['id']}: exit now leads to {outline.id}")
        if outline.id not in last["connects_to"]:
            last["connects_to"].append(outline.id)
        levels.append({**outline.model_dump(), "layout": None})

    def _remove_level(self, level_id: str) -> None:
        levels = self.world["world"]["levels"]
        gone = next(l for l in levels if l["id"] == level_id)
        onward = next((c for c in gone["connects_to"] if c != level_id), "end")
        levels.remove(gone)
        for level in levels:
            routed = (onward if c == level_id else c for c in level["connects_to"])
            level["connects_to"] = [c for c in dict.fromkeys(routed) if c not in ("end", level["id"])][:3]
            for placement in (level.get("layout") or {}).get("placements", []):
                if placement["kind"] == "exit" and placement["ref"] == level_id:
                    placement["ref"] = onward
                    self.auto.append(f"{level['id']}: exit to {level_id} now leads to {onward}")
        self.changed.add("world")

    async def _player(self, instruction: str) -> Outcome:
        roster = _roster_of(self.world)
        out = await llm(
            "fast", DESIGN.PLAYER_DESIGNER,
            DESIGN.player_prompt(self.brief, self.gdd, roster) + self.suffix(instruction, self.world["characters"]["player"]),
            PlayerCharacter, check=DESIGN.player_check(roster),
        )
        self.world["characters"]["player"] = out.value.model_dump()
        self.changed.add("world")
        return out

    async def _enemy(self, enemy_id: str, action: str, instruction: str) -> Outcome:
        enemies = self.world["characters"]["enemies"]
        if action == "delete":
            enemies[:] = [e for e in enemies if e["id"] != enemy_id]
            self._drop_placements("enemy_spawn", enemy_id)
            self.changed.add("world")
            return Outcome(output={"deleted": enemy_id})
        current = next((e for e in enemies if e["id"] == enemy_id), None)
        roster = _roster_of(self.world)
        entry = next((e for e in roster.enemies if e.id == enemy_id), None) or _new_entry(enemy_id, instruction)
        one = CharacterRoster.model_construct(player=roster.player, enemies=[entry], npcs=[])
        out = await llm(
            "fast", DESIGN.ENEMY_DESIGNER,
            DESIGN.enemies_prompt(self.brief, self.gdd, one) + self.suffix(instruction, current),
            EnemyRoster, check=DESIGN.enemies_check(one),
        )
        designed = out.value.enemies[0].model_dump()
        if current is None:
            enemies.append(designed)
        else:
            enemies[enemies.index(current)] = designed
        self.changed.add("world")
        return out

    async def _npc(self, npc_id: str, action: str, instruction: str) -> Outcome:
        npcs = self.world["characters"]["npcs"]
        if action == "delete":
            npcs[:] = [n for n in npcs if n["id"] != npc_id]
            self._drop_placements("npc", npc_id)
            self.changed.add("world")
            return Outcome(output={"deleted": npc_id})
        current = next((n for n in npcs if n["id"] == npc_id), None)
        roster = _roster_of(self.world)
        entry = next((n for n in roster.npcs if n.id == npc_id), None) or _new_entry(npc_id, instruction)
        one = CharacterRoster.model_construct(player=roster.player, enemies=[], npcs=[entry])
        out = await llm(
            "fast", DESIGN.NPC_DESIGNER,
            DESIGN.npcs_prompt(self.brief, self.gdd, one) + self.suffix(instruction, current),
            NpcRoster, check=DESIGN.npcs_check(one),
        )
        designed = out.value.npcs[0].model_dump()
        if current is None:
            npcs.append(designed)
        else:
            npcs[npcs.index(current)] = designed
        self.changed.add("world")
        return out

    def _drop_placements(self, kind: str, ref: str) -> None:
        for level in self.world["world"]["levels"]:
            if level.get("layout") is None:
                continue
            before = len(level["layout"]["placements"])
            level["layout"]["placements"] = [
                p for p in level["layout"]["placements"] if not (p["kind"] == kind and p["ref"] == ref)
            ]
            if len(level["layout"]["placements"]) < before:
                self.auto.append(f"{level['id']}: removed {kind.replace('_', ' ')} '{ref}'")

    # --- code ---

    def team(self):
        return programmers(self.brief, self.gdd, self.world, project.item_names(self.world))

    async def _code(self, part: str, action: str, instruction: str) -> Outcome:
        if not self.has_code:
            return Outcome(output={"skipped": "No game code yet; it will be written from the new design."})
        key = part if part in ("player", "rules") else "enemy_" + part.split(":", 1)[1]
        if action == "delete":
            self.scripts.pop(project.enemy_path(part.split(":", 1)[1]), None)
            self.changed.add("code")
            return Outcome(output={"deleted": key})
        programmer = next((p for p in self.team() if p.key == key), None)
        if programmer is None:
            raise RuntimeError(f"There's no {key.replace('_', ' ')} in the game to write a script for.")
        current = self.scripts.get(programmer.path)
        out = await llm(
            "fast", programmer.agent,
            programmer.prompt(None, None) + self.suffix(instruction, current.code if current else None),
            ScriptFile, temperature=0.3, check=programmer.check,
        )
        self.scripts[programmer.path] = out.value
        self.changed.add("code")
        return out

    async def complete_code(self) -> list[Outcome]:
        """New enemies get a script; deleted enemies lose theirs."""
        if not self.has_code:
            return []
        team = self.team()
        wanted = {p.path for p in team}
        for path in [p for p in self.scripts if p not in wanted]:
            del self.scripts[path]
            self.auto.append(f"removed {path}")
            self.changed.add("code")
        missing = [p for p in team if p.path not in self.scripts]
        results = await asyncio.gather(*(write_script(p) for p in missing), return_exceptions=True)
        outcomes = []
        for programmer, result in zip(missing, results):
            if isinstance(result, BaseException):
                raise RuntimeError(f"Couldn't write {programmer.path}: {result}")
            self.scripts[programmer.path] = result.value
            self.auto.append(f"wrote {programmer.path}")
            self.changed.add("code")
            outcomes.append(result)
        return outcomes

    # --- art ---

    def art_plan(self) -> ART.ArtPlan:
        return ART.ArtPlan.model_validate(self.art["plan"])

    async def _art_direction(self, instruction: str) -> Outcome:
        if not self.art:
            return Outcome(output={"skipped": "No art yet; create it from the Art step."})
        out = await llm(
            "reasoning", ART.ART_DIRECTOR,
            ART.direction_prompt(self.brief, self.gdd, self.world, painter.enabled())
            + self.suffix(instruction, self.art["plan"]),
            ART.ArtPlan, check=ART.plan_check(self.world), max_attempts=10,
        )
        self.art["plan"] = out.value.model_dump()
        # A new style means every drawing is redrawn in it.
        self.art["assets"] = []
        self.changed.add("art")
        return out

    async def _stage(self, instruction: str) -> Outcome:
        """Recast characters or redress props in the 2.5D view."""
        if not self.art:
            return Outcome(output={"skipped": "No art yet; create it from the Art step."})
        notes = {"cast:all": [f"The designer asked: \"{self.request}\". {instruction}"]}
        cast = await llm(
            "fast", SA.CASTING_AGENT,
            SA.casting_prompt(self.brief, self.world, notes, (self.art.get("stage") or {}).get("cast")),
            SA.Casting, temperature=0.3, check=SA.casting_check(self.world),
        )
        props = self.art["plan"].get("props", [])
        dressing = None
        outcomes = [cast]
        if props and any(w in (self.request + instruction).lower() for w in ("prop", "car", "crate", "lamp", "tree", "barrel", "dress")):
            dressed = await llm(
                "fast", SA.SET_DRESSER, SA.dressing_prompt(self.brief, props, {"prop:all": [instruction]}),
                SA.SetDressing, temperature=0.3, check=SA.dressing_check(props),
            )
            dressing = dressed.value
            outcomes.append(dressed)
        self.art["stage"] = SA.split_roles(self.world, SA.stage_dict(cast.value, dressing, self.art.get("stage") or None))
        self.changed.add("art")
        return combine(outcomes, {"cast": self.art["stage"].get("cast")})

    async def _direction(self, instruction: str) -> Outcome:
        """The Animation Director changes the camera or how characters move."""
        if not self.art:
            return Outcome(output={"skipped": "No art yet; create it from the Art step."})
        stage = self.art.get("stage") or {}
        current = {"camera": stage.get("camera"), "moves": stage.get("moves")}
        out = await llm(
            "fast", SA.ANIMATION_DIRECTOR,
            SA.direction_prompt(self.brief, self.world, current, f"{self.request} ({instruction})"),
            SA.Direction3D, temperature=0.3, check=SA.direction_check(self.world),
        )
        self.art["stage"] = SA.apply_direction(dict(stage), out.value)
        self.changed.add("art")
        return out

    async def _atmosphere(self, instruction: str) -> Outcome:
        if not self.art:
            return Outcome(output={"skipped": "No art yet; create it from the Art step."})
        out = await llm(
            "fast", ART.ATMOSPHERE_DIRECTOR,
            ART.atmosphere_prompt(self.brief, self.art_plan(), self.world)
            + self.suffix(instruction, self.art.get("atmosphere") or None),
            ART.Atmosphere, temperature=0.4, check=ART.atmosphere_check(self.world),
        )
        self.art["atmosphere"] = [m.model_dump() for m in out.value.levels]
        self.changed.add("art")
        return out

    async def _art(self, asset_id: str, action: str, instruction: str) -> Outcome:
        if not self.art:
            return Outcome(output={"skipped": "No art yet; create it from the Art step."})
        assets = self.art["assets"]
        if action == "delete":
            self.art["assets"] = [a for a in assets if a["id"] != asset_id]
            if asset_id.startswith("prop_"):
                self.art["plan"]["props"] = [p for p in self.art["plan"]["props"] if f"prop_{p['id']}" != asset_id]
            self.changed.add("art")
            return Outcome(output={"deleted": asset_id})
        plan = self.art_plan()
        spec = next((s for s in ART.asset_specs(self.world, plan) if s.id == asset_id), None)
        outcomes = []
        if spec is None and asset_id.startswith("prop_"):
            idea = await llm(
                "fast", ART.ART_DIRECTOR,
                f"GAME\n{self.brief.render()}\n\nZONE TYPES: {ART.zone_types(self.world)}\n\nYOUR TASK\nDescribe a new prop "
                f"with id '{asset_id.removeprefix('prop_')}' for one of those zone types." + self.suffix(instruction, None),
                ART.PropIdea,
            )
            self.art["plan"]["props"].append({**idea.value.model_dump(), "id": asset_id.removeprefix("prop_")})
            plan = self.art_plan()
            spec = next(s for s in ART.asset_specs(self.world, plan) if s.id == asset_id)
            outcomes.append(idea)
        if spec is None:
            kind = "tile" if asset_id.startswith("tile_") else "item" if asset_id.startswith("item_") else "character"
            spec = ART.AssetSpec(asset_id, kind, asset_id.split("_", 1)[-1].replace("_", " ").title(), instruction)
        current = next((a for a in assets if a["id"] == asset_id), None)
        drawings = {asset_id: {k: current[k] for k in ("svg", "webp", "prompt") if k in current}} if current else {}
        notes = {asset_id: [f"The designer asked: \"{self.request}\". {instruction}"]}
        made, failed = await make_units(self.brief, plan, [spec], drawings, notes)
        if failed or asset_id not in drawings:
            raise RuntimeError(f"The artist couldn't make {asset_id}.")
        if current and current.get("webp") and "webp" not in drawings[asset_id]:
            # Don't swap painted art for a drawing (e.g. when today's free images ran out mid-change).
            raise RuntimeError(f"{asset_id} couldn't be painted right now (free images used up?), so nothing was changed.")
        self.art["assets"] = [a for a in assets if a["id"] != asset_id] + [asset_entry(spec, drawings[asset_id])]
        self.changed.add("art")
        return combine(outcomes + made, {"made": asset_id, "painted": "webp" in drawings[asset_id]})

    async def complete_art(self) -> list[Outcome]:
        """Make art for anything the game now has but the art pack doesn't; drop art for things that are gone."""
        if not self.art:
            return []
        plan = self.art_plan()
        specs = ART.asset_specs(self.world, plan)
        wanted = {s.id for s in specs}
        kept = [a for a in self.art["assets"] if a["id"] in wanted or a["kind"] == "tile"]
        for gone in {a["id"] for a in self.art["assets"]} - {a["id"] for a in kept}:
            self.auto.append(f"removed art {gone}")
            self.changed.add("art")
        self.art["assets"] = kept
        have = {a["id"] for a in kept}
        missing = [s for s in specs if s.id not in have]
        if not missing:
            return []
        drawings: dict[str, dict] = {}
        outcomes, failed = await make_units(self.brief, plan, missing, drawings)
        for spec in missing:
            if spec.id in drawings:
                self.art["assets"].append(asset_entry(spec, drawings[spec.id]))
                self.auto.append(f"{'painted' if 'webp' in drawings[spec.id] else 'drew'} {spec.id}")
                self.changed.add("art")
        if failed:
            logger.warning("Auto art failed for %s", failed)
        return outcomes

    # --- release ---

    async def _store_page(self, instruction: str) -> Outcome:
        if not self.build:
            return Outcome(output={"skipped": "No release yet."})
        controls = self.build.get("controls", "")
        out = await llm(
            "fast", GAME_BUILDER,
            store_prompt(self.brief, self.gdd, self.world, controls, None) + self.suffix(instruction, self.build["store_page"]),
            StorePage,
        )
        self.build["store_page"] = out.value.model_dump()
        self.changed.add("build")
        return out

    def files(self) -> dict[str, str]:
        scripts = {path: s.code for path, s in self.scripts.items()}
        return project.assemble(self.gdd, self.world, scripts, godot.engine_version(), self.art)


async def _apply_change(run_id: uuid.UUID, project_id: uuid.UUID, brief: GameBrief) -> None:
    change = _change(apply_run_id=run_id)
    try:
        docs = current_docs(project_id)
        work = Workspace(brief, change.request, docs, _project_fields(project_id))
        tasks = ordered_tasks(change.plan)
        keys = [f"t{i}" for i in range(1, len(tasks) + 1)]
        done: list[dict[str, Any]] = []
        extra: list[Outcome] = []

        async def run_batch(batch: list[tuple[str, dict]]) -> None:
            results = await asyncio.gather(
                *(tracked(run_id, key, lambda t=t: work.run(t)) for key, t in batch), return_exceptions=True
            )
            failures = [r for r in results if isinstance(r, BaseException)]
            if failures:
                raise RuntimeError(f"{len(failures)} agent(s) couldn't make their part of the change: {failures[0]}")
            done.extend(
                {"target": t["target"], "action": t["action"], "agent": t["agent"], "model": r.model}
                for (_, t), r in zip(batch, results)
            )

        # Run layer by layer (and the "first" tasks of a layer before the rest).
        for group in sorted({_order(t) for t in tasks}):
            batch = [(k, t) for k, t in zip(keys, tasks) if _order(t) == group]
            await run_batch(batch)
        # Keep the game whole around what the agents did.
        if work.world is not None:
            extra += await work.complete_code()
            extra += await work.complete_art()

        state: dict[str, Any] = {"smoke": None, "rounds": 0, "shots": None}

        async def verify() -> Outcome:
            if not work.scripts:
                return combine(extra, {"skipped": "No game code to check yet.", "kept_consistent": work.auto})
            level_count = len(work.world["world"]["levels"])
            result = await asyncio.to_thread(godot.smoke_test, work.files(), level_count)
            result, rounds, fixes = await repair(work.team(), work.scripts, work.files, level_count, result)
            if rounds:
                work.changed.add("code")
            if result.ran and not result.passed:
                raise RuntimeError(
                    "The changed game doesn't pass the Godot check, so nothing was saved: "
                    + "; ".join(e.render() for e in result.errors[:3])
                )
            state["smoke"], state["rounds"] = result, rounds
            return combine(extra + fixes, {"passed": result.passed, "levels_ok": result.levels_ok, "fix_rounds": rounds,
                                           "kept_consistent": work.auto})

        await tracked(run_id, "verify", verify)

        async def save() -> Outcome:
            new: dict[str, int] = {}
            if "project" in work.changed:
                with db_session.SessionLocal() as db:
                    p = db.get(Project, project_id)
                    for name, value in work.fields.items():
                        setattr(p, name, GameEngine(value) if name == "game_engine" else Platform(value) if name == "platform" else value)
                    db.commit()
            if "gdd" in work.changed:
                new["gdd"] = save_document(project_id, run_id, "gdd", work.gdd)
            if "world" in work.changed:
                new["world"] = save_document(project_id, run_id, "world", work.world)
            if "art" in work.changed or ("world" in work.changed and work.art):
                sheet = await asyncio.to_thread(
                    render.contact_sheet,
                    [{k: a[k] for k in ("id", "kind", "svg", "webp") if k in a} for a in work.art["assets"]],
                )
                if sheet.png:
                    work.art["sheet_png"] = base64.b64encode(sheet.png).decode()
                if settings.art_screenshots and work.scripts:
                    shots = await asyncio.to_thread(render.screenshots, work.files())
                    if shots:
                        work.art["screenshots"] = {n: base64.b64encode(d).decode() for n, d in shots.items()}
                work.art["missing"] = []
                new["art"] = save_document(project_id, run_id, "art", work.art)
            if work.has_code and ({"code", "world", "gdd", "art"} & work.changed):
                gdd_doc = SimpleNamespace(content=work.gdd, version=new.get("gdd", docs["gdd"].version))
                world_doc = SimpleNamespace(content=work.world, version=new.get("world", docs["world"].version))
                smoke = state["smoke"] or godot.SmokeResult(ran=False, passed=False)
                new["code"], _ = await save_code(
                    run_id, project_id, gdd_doc, world_doc, work.scripts, work.files(), smoke, state["rounds"]
                )
            if "build" in work.changed:
                new["build"] = save_document(project_id, run_id, "build", work.build)
            if change.revert_of:
                _update_change(change.revert_of, status="reverted")
            _update_change(
                change.id,
                status="applied",
                new_versions=new,
                result={"changed": done, "versions": new, "fix_rounds": state["rounds"], "auto": work.auto,
                        "project": work.fields if "project" in work.changed else None,
                        "project_before": work.fields_before if "project" in work.changed else None},
            )
            return Outcome(output={"versions": new})

        await tracked(run_id, "save", save)
    except Exception as error:
        _update_change(change.id, status="failed", error=str(error)[:2000])
        raise


async def run_plan(run_id: uuid.UUID) -> None:
    await execute_run(run_id, _plan_change, None)


async def run_apply(run_id: uuid.UUID) -> None:
    await execute_run(run_id, _apply_change, None)


def run_plan_sync(run_id: uuid.UUID) -> None:
    run_sync(run_plan, run_id)


def run_apply_sync(run_id: uuid.UUID) -> None:
    run_sync(run_apply, run_id)
