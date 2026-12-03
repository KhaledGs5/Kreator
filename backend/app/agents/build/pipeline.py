"""Build workflow: store page → final engine check → portable Windows build.

The build is a folder with the game, the Godot runtime and Play.bat, zipped, so it
runs on Windows with nothing installed.
"""

import asyncio
import base64
import uuid
import zipfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app.agents.art import render
from app.agents.code import godot, stage, project
from app.agents.code.pipeline import output_dir
from app.agents.runtime import GameBrief, Outcome, execute_run, latest_document, llm, save_document, tracked, run_sync
from app.core.config import settings
from app.models.project import ProjectStatus

GAME_BUILDER = "the Game Builder"

TASK_PLAN: list[tuple[str, str, str, str]] = [
    ("store_page", "Store page", "Game Builder", "write"),
    ("verify", "Final engine check", "Godot engine", "verify"),
    ("screens", "Store screenshots", "Godot engine", "verify"),
    ("trailer", "Gameplay trailer", "Godot engine", "package"),
    ("bundle", "Windows build", "Game Builder", "package"),
]


class StorePage(BaseModel):
    title: str
    tagline: str
    short_description: str = Field(description="one sentence, under 160 characters")
    description: str = Field(description="two short paragraphs separated by a blank line")
    features: list[str] = Field(min_length=3, max_length=6, description="a selling point, one line")
    how_to_play: list[str] = Field(min_length=3, max_length=6, description="one tip for new players")


def store_prompt(brief: GameBrief, gdd: dict, world: dict, controls: str, test: dict | None) -> str:
    facts = {
        "concept": gdd["concept"],
        "mechanics": [m["name"] for m in gdd["sections"]["gameplay"]["mechanics"]],
        "levels": [l["name"] for l in world["world"]["levels"]],
        "enemies": [e["name"] for e in world["characters"]["enemies"]],
        "controls": controls,
    }
    if test:
        facts["play_test"] = {
            "levels_finished_by_test_bot": test["after"]["levels_passed"],
            "levels_total": len(world["world"]["levels"]),
        }
    look = (
        "a short 2.5D game: a 3D world seen from an angled camera, with animated low-poly characters, real-time "
        "lighting, shadows and weather"
        if stage.available()
        else "a short 2D prototype with painted or simple drawn graphics"
    )
    return (
        f"GAME\n{brief.render()}\n\nFACTS\n{facts}\n\n"
        f"YOUR TASK\nWrite the store page for this game's first playable release. Be honest: it is {look}. Sell "
        "what is actually in it (the levels, enemies and mechanics listed), not features it doesn't have. "
        "how_to_play tips must use the real controls."
    )


def _play_bat() -> str:
    return '@echo off\r\ncd /d "%~dp0"\r\nstart "" "engine\\godot.exe" --path game\r\n'


def _readme(store: StorePage, controls: str) -> str:
    features = "\r\n".join(f"  - {f}" for f in store.features)
    tips = "\r\n".join(f"  - {t}" for t in store.how_to_play)
    return (
        f"{store.title}\r\n{store.tagline}\r\n\r\n{store.description}\r\n\r\nFEATURES\r\n{features}\r\n\r\n"
        f"HOW TO PLAY\r\n{tips}\r\n\r\nCONTROLS\r\n  {controls}\r\n\r\n"
        "RUN IT\r\n  Double-click Play.bat. Nothing else needs to be installed.\r\n"
        "  To change the game, open game\\project.godot in the Godot editor (engine\\godot.exe --editor --path game).\r\n\r\n"
        "Made with Kreator.\r\n"
    )


def build_bundle(files: dict[str, str], store: StorePage, controls: str, target: Path) -> dict[str, Any]:
    """Zip the game, the Godot runtime and a launcher into one portable Windows build."""
    engine = godot.find_godot_gui()
    if engine is None:
        raise RuntimeError("Godot is not installed, so there's no runtime to bundle.")
    target.parent.mkdir(parents=True, exist_ok=True)
    root = target.stem
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path, content in files.items():
            archive.writestr(f"{root}/game/{path}", content)
        for path, source in stage.binary_files(files).items():
            archive.write(source, f"{root}/game/{path}")
        archive.write(engine, f"{root}/engine/godot.exe")
        archive.writestr(f"{root}/Play.bat", _play_bat())
        archive.writestr(f"{root}/README.txt", _readme(store, controls))
    return {"path": str(target), "file": target.name, "bytes": target.stat().st_size}


async def _build(run_id: uuid.UUID, project_id: uuid.UUID, brief: GameBrief) -> None:
    gdd_doc = latest_document(project_id, "gdd")
    world_doc = latest_document(project_id, "world")
    code_doc = latest_document(project_id, "code")
    test_doc = latest_document(project_id, "test")
    if gdd_doc is None or world_doc is None or code_doc is None:
        raise RuntimeError("Generate the game code first.")
    gdd, world, code = gdd_doc.content, world_doc.content, code_doc.content
    # Always ship the latest art with the latest agent-written scripts.
    art_doc = latest_document(project_id, "art")
    scripts = {path: code["files"][path] for path in code["generated_files"]}
    files: dict[str, str] = project.assemble(gdd, world, scripts, godot.engine_version(), art_doc.content if art_doc else None)
    controls = project.world_data(gdd, world)["controls_help"]

    store_outcome = await tracked(
        run_id,
        "store_page",
        lambda: llm(
            "fast",
            GAME_BUILDER,
            store_prompt(brief, gdd, world, controls, test_doc.content if test_doc else None),
            StorePage,
        ),
    )
    store: StorePage = store_outcome.value

    async def verify() -> Outcome:
        result = await asyncio.to_thread(godot.smoke_test, files, len(world["world"]["levels"]))
        if result.ran and not result.passed:
            raise RuntimeError("The game no longer passes the engine check: " + "; ".join(e.render() for e in result.errors[:3]))
        return Outcome(
            output={"ran": result.ran, "passed": result.passed, "levels_ok": result.levels_ok},
            value=result,
            provider="godot",
            model=f"Godot {godot.engine_version()}",
        )

    verified: godot.SmokeResult = (await tracked(run_id, "verify", verify)).value

    async def screens() -> Outcome:
        if not settings.art_screenshots:
            return Outcome(output={"skipped": "Screenshots are turned off (ART_SCREENSHOTS=false)."}, value={})
        shots = await asyncio.to_thread(render.screenshots, files)
        return Outcome(output={"screenshots": sorted(shots)}, value=shots, provider="godot", model=f"Godot {godot.engine_version()}")

    shots: dict[str, bytes] = (await tracked(run_id, "screens", screens)).value

    directory = output_dir(project_id, gdd["concept"]["title"])

    async def trailer() -> Outcome:
        if not settings.art_screenshots:
            return Outcome(output={"skipped": "Recording is off (ART_SCREENSHOTS=false)."}, value=None)
        target = directory.parent / f"{directory.name}-builds" / f"{directory.name}-trailer-v{code_doc.version}.mp4"
        video = await asyncio.to_thread(godot.record_trailer, files, target)
        if video is None:
            return Outcome(output={"skipped": "No window could be opened to record the trailer."}, value=None)
        info = {"path": str(video), "file": video.name, "bytes": video.stat().st_size}
        return Outcome(output={"file": video.name, "megabytes": round(info["bytes"] / 1e6, 1)}, value=info,
                       provider="godot", model=f"Godot {godot.engine_version()}")

    trailer_info = (await tracked(run_id, "trailer", trailer)).value

    async def bundle() -> Outcome:
        target = directory.parent / f"{directory.name}-builds" / f"{directory.name}-windows-v{code_doc.version}.zip"
        info = await asyncio.to_thread(build_bundle, files, store, controls, target)
        document = {
            "schema_version": 1,
            "code_version": code_doc.version,
            "test_version": test_doc.version if test_doc else None,
            "art_version": art_doc.version if art_doc else None,
            "screenshots": {name: base64.b64encode(data).decode() for name, data in shots.items()},
            "store_page": store.model_dump(),
            "controls": controls,
            "verified": verified.passed,
            "bundle": info,
            "trailer": trailer_info,
            "engine_version": godot.engine_version(),
        }
        version = save_document(project_id, run_id, "build", document)
        return Outcome(output={"version": version, "file": info["file"], "megabytes": round(info["bytes"] / 1e6, 1)})

    await tracked(run_id, "bundle", bundle)


async def run_build_pipeline(run_id: uuid.UUID) -> None:
    await execute_run(run_id, _build, ProjectStatus.completed)


def run_build_pipeline_sync(run_id: uuid.UUID) -> None:
    """Entry point for FastAPI background tasks (runs in a worker thread)."""
    run_sync(run_build_pipeline, run_id)
