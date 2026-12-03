"""Art workflow: direction → parallel artists → render → critic (with eyes) → redraws → art pack.

plan:     the Art Director sets one style (palette, outline, rules, lighting, props per zone type)
draw:     with an image model configured (Cloudflare), painters write a prompt per asset, FLUX paints it and
          code cuts it out, trims it and makes tiles seamless (art/imaging.py). Otherwise, or when the day's
          free images run out, tile, character, item and prop artists draw SVG; every drawing must parse,
          use the palette and follow the canvas rules before it is accepted
check:    Godot draws a contact sheet of every asset, and screenshots of the game wearing the art
review:   a vision model looks at both and flags assets by id
revision: only flagged (or undrawable) assets are redrawn, with the critic's notes
merge:    one versioned "art" document the game framework uses
"""

import asyncio
import base64
import logging
import uuid
from typing import Any

from app.agents.art import agents as A
from app.agents.art import imaging, render
from app.agents.art import stage_agents as SA
from app.agents.code import stage as stage_library
from app.agents.code import godot, project
from app.agents.runtime import GameBrief, Outcome, combine, execute_run, latest_document, llm, save_document, tracked, run_sync
from app.core.config import settings
from app.llm.painter import PaintError, PainterUnavailable, PromptBlocked, painter
from app.llm.router import LLMError

logger = logging.getLogger(__name__)

KINDS = ("tile", "character", "item", "prop")
TASK_PLAN: list[tuple[str, str, str, str]] = [
    ("direction", "Art direction", "Art Director", "plan"),
    ("tile", "Ground and area tiles", "Tile Artists", "draw"),
    ("character", "Characters", "Character Artists", "draw"),
    ("item", "Item icons", "Item Artists", "draw"),
    ("prop", "Props", "Prop Artists", "draw"),
    ("atmosphere", "Weather, fog and colour grade", "Atmosphere Director", "draw"),
    ("casting", "3D casting and set dressing", "Casting Agent", "draw"),
    ("render", "Contact sheet", "Godot engine", "check"),
    ("screens", "In-game screenshots", "Godot engine", "check"),
    ("critique", "Art review", "Art Critic", "review"),
    ("stage_review", "3D stage review", "Stage Critic", "review"),
    ("revision", "Redraw flagged art", "Artists", "revision"),
    ("merge", "Merge art pack", "Merger", "merge"),
]


def _draw(brief: GameBrief, plan: A.ArtPlan, unit: list[A.AssetSpec], feedback: dict[str, list[str]] | None = None):
    return llm(
        "art",
        A.ARTISTS[unit[0].kind],
        A.draw_prompt(brief, plan, unit, feedback),
        A.DrawingSet,
        temperature=0.6,
        check=A.draw_check(unit, plan),
        # Tiles have the strictest rules (seamless, low contrast), so they get more tries.
        max_attempts=9 if unit[0].kind == "tile" else 6,
    )


# An asset's image: {"svg": ...} when drawn, {"webp": base64, "prompt": ...} when painted.
Entry = dict[str, str]


async def _draw_unit(
    brief: GameBrief, plan: A.ArtPlan, unit: list[A.AssetSpec], drawings: dict[str, Entry],
    feedback: dict[str, list[str]] | None = None,
) -> tuple[list[Outcome], list[str]]:
    """SVG artists draw one unit; a unit that fails leaves its assets out (the game falls back to shapes)."""
    try:
        result = await _draw(brief, plan, unit, feedback)
    except Exception as error:
        logger.warning("Art unit %s failed: %s", [s.id for s in unit], error)
        return [], [s.id for s in unit]
    for drawing in result.value.drawings:
        drawings[drawing.id] = {"svg": drawing.svg}
    return [result], []


def _clean_up(spec: A.AssetSpec, painted: bytes) -> Entry:
    """Cut out / make seamless, plus a normal map so the game's lights can shade it."""
    tile = spec.kind == "tile"
    image = imaging.tile(painted) if tile else imaging.sprite(painted, spec.kind)
    return {"webp": image, "normal": imaging.normal_map(image, tile=tile)}


async def _paint_one(brief: GameBrief, plan: A.ArtPlan, spec: A.AssetSpec, subject: str) -> Entry:
    """Paint and clean up one image. Unusable images are painted once more; prompts the safety filter
    refuses are reworded safely, then reduced to the asset's name."""
    reason, blocked = "", 0
    for _ in range(4):
        try:
            image = await painter.paint(A.full_prompt(plan, spec, subject + (f" ({reason})" if reason else "")))
        except PromptBlocked:
            blocked += 1
            if blocked == 1:
                try:
                    subject = (await llm("fast", A.PAINTERS[spec.kind], A.safe_prompt_request(spec, subject),
                                         A.SafePrompt, temperature=0.4)).value.prompt
                    continue
                except LLMError:
                    pass
            if subject == A.plain_prompt(spec):
                raise
            subject = A.plain_prompt(spec)
            continue
        try:
            return {**await asyncio.to_thread(_clean_up, spec, image), "prompt": subject}
        except imaging.AssetRejected as error:
            if reason:
                raise PaintError(f"{spec.id}: {error}") from error
            reason = str(error)
    raise PaintError(f"{spec.id}: couldn't paint it")


async def _paint_best(brief: GameBrief, plan: A.ArtPlan, spec: A.AssetSpec, subject: str) -> Entry:
    """Characters get several painted options; the critic, looking at them side by side, keeps the best."""
    count = max(1, settings.art_candidates) if spec.kind == "character" else 1
    if count == 1:
        return await _paint_one(brief, plan, spec, subject)
    results = await asyncio.gather(*(_paint_one(brief, plan, spec, subject) for _ in range(count)), return_exceptions=True)
    options = [r for r in results if not isinstance(r, BaseException)]
    if not options:
        unavailable = [r for r in results if isinstance(r, PainterUnavailable)]
        raise unavailable[0] if unavailable else results[0]
    if len(options) == 1:
        return options[0]
    try:
        sheet = await asyncio.to_thread(imaging.side_by_side, [o["webp"] for o in options])
        pick = (
            await llm(
                "vision", A.ART_CRITIC, A.pick_prompt(brief, plan, spec, len(options)), A.Pick, temperature=0.2,
                images=[sheet], check=lambda p: None if p.better <= len(options) else f"answer 1-{len(options)}",
            )
        ).value
        return {**options[pick.better - 1], "picked": f"option {pick.better} of {len(options)}: {pick.reason}"}
    except LLMError as error:
        logger.info("No critic to pick %s (%s); keeping the first option", spec.id, error)
        return options[0]


async def _paint_unit(
    brief: GameBrief, plan: A.ArtPlan, unit: list[A.AssetSpec], drawings: dict[str, Entry],
    feedback: dict[str, list[str]] | None = None,
) -> tuple[list[Outcome], list[str]]:
    """A painter writes the prompts; the image model paints each asset; code cleans each one up.

    Raises PainterUnavailable when the image model can't be used, so the caller can draw instead.
    """
    current = {s.id: drawings[s.id]["prompt"] for s in unit if drawings.get(s.id, {}).get("prompt")}
    written = await llm(
        "fast", A.PAINTERS[unit[0].kind], A.paint_request(brief, plan, unit, feedback, current), A.PaintPrompts,
        temperature=0.6, check=A.paint_check(unit),
    )
    prompts = {p.id: p.prompt for p in written.value.prompts}
    results = await asyncio.gather(*(_paint_best(brief, plan, s, prompts[s.id]) for s in unit), return_exceptions=True)
    for spec, result in zip(unit, results):
        if not isinstance(result, BaseException):
            drawings[spec.id] = result
    if any(isinstance(r, PainterUnavailable) for r in results):
        raise PainterUnavailable("Today's free images ran out")  # what was painted is kept
    failed = [spec.id for spec, result in zip(unit, results) if isinstance(result, BaseException)]
    for spec_id, result in zip([s.id for s in unit], results):
        if isinstance(result, BaseException):
            logger.warning("Painting %s failed: %s", spec_id, result)
    image_outcome = Outcome(output=None, provider="cloudflare", model="FLUX.1 schnell", attempts=len(unit) - len(failed))
    return [written, image_outcome], failed


async def make_units(
    brief: GameBrief, plan: A.ArtPlan, specs: list[A.AssetSpec], drawings: dict[str, Entry],
    feedback: dict[str, list[str]] | None = None,
) -> tuple[list[Outcome], list[str]]:
    """Make art for `specs` in parallel: painted while the image model is available, drawn otherwise.

    Fills `drawings` in place; returns the outcomes and the ids that couldn't be made.
    """
    before = {s.id: drawings.get(s.id) for s in specs}

    async def unit_job(unit: list[A.AssetSpec]) -> tuple[list[Outcome], list[str]]:
        outcomes: list[Outcome] = []
        if painter.enabled():
            try:
                outcomes, failed = await _paint_unit(brief, plan, unit, drawings, feedback)
                if not failed:
                    return outcomes, []
                logger.info("Couldn't paint %s; drawing them instead", failed)
            except PainterUnavailable as error:
                logger.info("Painting unavailable (%s); drawing the rest of %s", error, [s.id for s in unit])
            except LLMError as error:
                logger.warning("Paint prompts for %s failed: %s", [s.id for s in unit], error)
        # Draw whatever this call hasn't made yet: a drawn asset beats a missing one.
        todo = [s for s in unit if drawings.get(s.id) is before[s.id]]
        results = await asyncio.gather(*(_draw_unit(brief, plan, u, drawings, feedback) for u in A.groups(todo)))
        return outcomes + [o for r in results for o in r[0]], [i for r in results for i in r[1]]

    units = A.paint_groups(specs) if painter.enabled() else A.groups(specs)
    results = await asyncio.gather(*(unit_job(u) for u in units))
    return [o for r in results for o in r[0]], [i for r in results for i in r[1]]


def asset_entry(spec: A.AssetSpec, image: Entry) -> dict[str, Any]:
    entry = {"id": spec.id, "kind": spec.kind, "name": spec.name, **image}
    if spec.kind == "prop":
        entry["size"] = spec.size
    return entry


def art_content(
    plan: A.ArtPlan, specs: list[A.AssetSpec], drawings: dict[str, Entry], atmosphere: list[dict] | None = None,
    stage: dict | None = None,
) -> dict[str, Any]:
    """The shape project.assemble() and the studio read."""
    return {
        "plan": plan.model_dump(),
        "atmosphere": atmosphere or [],
        "stage": stage or {},
        "assets": [asset_entry(s, drawings[s.id]) for s in specs if s.id in drawings],
    }


def _b64(data: bytes | None) -> str | None:
    return base64.b64encode(data).decode() if data else None


async def _make_art(run_id: uuid.UUID, project_id: uuid.UUID, brief: GameBrief) -> None:
    gdd_doc = latest_document(project_id, "gdd")
    world_doc = latest_document(project_id, "world")
    if gdd_doc is None or world_doc is None:
        raise RuntimeError("Design the world and characters first.")
    gdd, world = gdd_doc.content, world_doc.content
    code_doc = latest_document(project_id, "code")
    scripts = {p: code_doc.content["files"][p] for p in code_doc.content["generated_files"]} if code_doc else {}

    plan: A.ArtPlan = (
        await tracked(
            run_id,
            "direction",
            lambda: llm(
                "reasoning", A.ART_DIRECTOR, A.direction_prompt(brief, gdd, world, painter.enabled()), A.ArtPlan,
                check=A.plan_check(world),
                max_attempts=10,
            ),
        )
    ).value
    specs = A.asset_specs(world, plan)
    by_id = {s.id: s for s in specs}
    drawings: dict[str, Entry] = {}
    missing: list[str] = []

    # Draw: four teams of artists work at once, each making its own assets in parallel.
    async def draw_kind(kind: str) -> Outcome:
        kind_specs = [s for s in specs if s.kind == kind]
        outcomes, failed = await make_units(brief, plan, kind_specs, drawings)
        missing.extend(failed)
        made = [s.id for s in kind_specs if s.id in drawings]
        painted = sum("webp" in drawings[i] for i in made)
        return combine(outcomes, {"made": len(made), "painted": painted, "drawn": len(made) - painted, "failed": failed})

    atmosphere: list[dict] = []

    async def set_atmosphere() -> Outcome:
        try:
            out = await llm("fast", A.ATMOSPHERE_DIRECTOR, A.atmosphere_prompt(brief, plan, world), A.Atmosphere,
                            temperature=0.6, check=A.atmosphere_check(world))
        except LLMError as error:
            return Outcome(output={"skipped": f"Default atmosphere: {str(error)[:200]}"})
        atmosphere.extend(m.model_dump() for m in out.value.levels)
        return out

    # The 3D crew: who plays each character, which model stands in for each prop.
    stage: dict = {}
    prop_list = [p.model_dump() for p in plan.props]

    async def cast_and_dress(feedback: dict[str, list[str]] | None = None) -> list[Outcome]:
        jobs = []
        cast_notes = {k: v for k, v in (feedback or {}).items() if k.startswith("cast:")}
        prop_notes = {k: v for k, v in (feedback or {}).items() if k.startswith("prop:")}
        if feedback is None or cast_notes:
            jobs.append(llm("fast", SA.CASTING_AGENT, SA.casting_prompt(brief, world, cast_notes or None, stage.get("cast") or None),
                            SA.Casting, temperature=0.3, check=SA.casting_check(world)))
        if prop_list and (feedback is None or prop_notes):
            jobs.append(llm("fast", SA.SET_DRESSER, SA.dressing_prompt(brief, prop_list, prop_notes or None),
                            SA.SetDressing, temperature=0.3, check=SA.dressing_check(prop_list)))
        if feedback is None:
            jobs.append(llm("fast", SA.ANIMATION_DIRECTOR, SA.direction_prompt(brief, world), SA.Direction3D,
                            temperature=0.4, check=SA.direction_check(world)))
        results = await asyncio.gather(*jobs, return_exceptions=True)
        outcomes = [r for r in results if not isinstance(r, BaseException)]
        casting = next((o.value for o in outcomes if isinstance(o.value, SA.Casting)), None)
        dressing = next((o.value for o in outcomes if isinstance(o.value, SA.SetDressing)), None)
        direction = next((o.value for o in outcomes if isinstance(o.value, SA.Direction3D)), None)
        stage.update(SA.split_roles(world, SA.stage_dict(casting, dressing, stage or None)))
        if direction is not None:
            SA.apply_direction(stage, direction)
        return outcomes

    async def set_stage() -> Outcome:
        if not stage_library.available():
            return Outcome(output={"skipped": "The 2.5D view is off or its 3D library isn't installed yet."})
        outcomes = await cast_and_dress()
        return combine(outcomes, {"cast": stage.get("cast"), "props": len(stage.get("props", {}))})

    await asyncio.gather(
        *(tracked(run_id, kind, lambda kind=kind: draw_kind(kind)) for kind in KINDS),
        tracked(run_id, "atmosphere", set_atmosphere),
        tracked(run_id, "casting", set_stage),
    )
    if not drawings:
        raise RuntimeError("No art could be drawn.")

    def sheet_assets() -> list[dict]:
        return [{"id": s.id, "kind": s.kind, **drawings[s.id]} for s in specs if s.id in drawings]

    async def draw_sheet() -> Outcome:
        result = await asyncio.to_thread(render.contact_sheet, sheet_assets())
        for asset_id in result.failed:
            drawings.pop(asset_id, None)
        return Outcome(
            output={"rendered": len(sheet_assets()), "failed": result.failed},
            value=result,
            provider="godot",
            model=f"Godot {godot.engine_version()}",
        )

    sheet: render.SheetResult = (await tracked(run_id, "render", draw_sheet)).value
    undrawable = list(sheet.failed)

    def game_files() -> dict[str, str]:
        return project.assemble(
            gdd, world, scripts, godot.engine_version(), art_content(plan, specs, drawings, atmosphere, stage)
        )

    async def take_screens() -> Outcome:
        if not settings.art_screenshots:
            return Outcome(output={"skipped": "Screenshots are turned off (ART_SCREENSHOTS=false)."}, value={})
        shots = await asyncio.to_thread(render.screenshots, game_files())
        return Outcome(output={"screenshots": sorted(shots)}, value=shots, provider="godot", model=f"Godot {godot.engine_version()}")

    shots: dict[str, bytes] = (await tracked(run_id, "screens", take_screens)).value

    # Review: the critic sees the sheet and the game itself.
    drawn_specs = [s for s in specs if s.id in drawings]
    layout = render.sheet_layout(drawn_specs)
    screen_images = list(shots.values())[:4]

    async def critique() -> Outcome:
        if sheet.png is None:
            return Outcome(output={"skipped": "No contact sheet to review."}, value=None)
        try:
            return await llm(
                "vision",
                A.ART_CRITIC,
                A.critique_prompt(brief, plan, layout, bool(screen_images)),
                A.ArtReview,
                temperature=0.2,
                check=A.critique_check(drawn_specs),
                images=[sheet.png, *screen_images],
            )
        except LLMError as error:
            # No free vision model available right now: keep the art as drawn.
            return Outcome(output={"skipped": f"No vision model answered: {str(error)[:200]}"}, value=None)

    review: A.ArtReview | None = (await tracked(run_id, "critique", critique)).value

    # The Stage Critic looks at the 3D view and sends wrong casting or props back to the crew.
    stage_feedback: dict[str, list[str]] = {}

    async def review_stage() -> Outcome:
        if not stage or not screen_images:
            return Outcome(output={"skipped": "No 3D screenshots to review."}, value=None)
        try:
            out = await llm("vision", SA.STAGE_CRITIC, SA.review_prompt(brief, world, stage), SA.StageReview,
                            temperature=0.2, images=screen_images, check=SA.review_check(SA.targets(world, stage)))
        except LLMError as error:
            return Outcome(output={"skipped": f"No vision model answered: {str(error)[:200]}"}, value=None)
        for issue in out.value.issues:
            stage_feedback.setdefault(issue.target, []).append(f"{issue.problem} Fix: {issue.fix}")
        return out

    stage_review: SA.StageReview | None = (await tracked(run_id, "stage_review", review_stage)).value

    feedback: dict[str, list[str]] = {}
    if review is not None:
        for issue in review.issues:
            feedback.setdefault(issue.asset, []).append(f"{issue.problem} Fix: {issue.fix}")
    for asset_id in undrawable + missing:
        feedback.setdefault(asset_id, []).append("The previous image could not be used; make it again, simpler and clearer.")
    revised: list[str] = []

    async def revise() -> Outcome:
        targets = [by_id[i] for i in feedback if i in by_id]
        recast: list[Outcome] = await cast_and_dress(stage_feedback) if stage_feedback else []
        if recast:
            revised.extend(stage_feedback)
        if not targets:
            return combine(recast, {"revised": list(stage_feedback), "note": "Nothing to redraw."})
        # Redraw each flagged asset on its own, with its notes.
        before = dict(drawings)
        outcomes, failed = await make_units(brief, plan, targets, drawings, feedback)
        redrawn = [s.id for s in targets if s.id not in failed and s.id in drawings]
        if redrawn:
            check = await asyncio.to_thread(render.contact_sheet, [a for a in sheet_assets() if a["id"] in redrawn])
            for asset_id in check.failed:
                if asset_id in before:
                    drawings[asset_id] = before[asset_id]
                else:
                    drawings.pop(asset_id, None)
            redrawn = [i for i in redrawn if i not in check.failed]
        revised.extend(redrawn)
        return combine(outcomes + recast, {"revised": redrawn + list(stage_feedback), "failed": failed})

    await tracked(run_id, "revision", revise)

    async def merge() -> Outcome:
        final_sheet, final_shots = sheet.png, shots
        if revised:
            final_sheet = (await asyncio.to_thread(render.contact_sheet, sheet_assets())).png or sheet.png
            if settings.art_screenshots:
                final_shots = await asyncio.to_thread(render.screenshots, game_files()) or shots
        document = {
            "schema_version": 1,
            "gdd_version": gdd_doc.version,
            "world_version": world_doc.version,
            **art_content(plan, specs, drawings, atmosphere, stage),
            "stage_review": stage_review.model_dump() if stage_review else None,
            "missing": [s.id for s in specs if s.id not in drawings],
            "review": review.model_dump() if review else None,
            "revised": revised,
            "sheet_png": _b64(final_sheet),
            "screenshots": {name: _b64(data) for name, data in final_shots.items()},
        }
        version = save_document(project_id, run_id, "art", document)
        return Outcome(output={"version": version, "assets": len(document["assets"]), "missing": document["missing"]})

    await tracked(run_id, "merge", merge)


async def run_art_pipeline(run_id: uuid.UUID) -> None:
    # Art is optional polish: it never changes the project's pipeline status.
    await execute_run(run_id, _make_art, None)


def run_art_pipeline_sync(run_id: uuid.UUID) -> None:
    """Entry point for FastAPI background tasks (runs in a worker thread)."""
    run_sync(run_art_pipeline, run_id)
