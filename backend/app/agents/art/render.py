"""Renders art with Godot: a contact sheet of every asset, and in-game screenshots.

The contact sheet runs headless (Godot rasterizes SVG on the CPU). Screenshots need
the real renderer, so they open a small Godot window for a few seconds.
"""

import json
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from app.agents.code import godot
from app.agents.code.project import write_project

COLUMNS = 6
CELL = 144

SHEET_SCRIPT = """extends SceneTree
# Renders every asset in res://assets.json into one contact sheet PNG.

const CELL := %(cell)d
const COLUMNS := %(columns)d


func _init() -> void:
    var specs: Array = JSON.parse_string(FileAccess.get_file_as_string("res://assets.json"))
    var rows := int(ceil(specs.size() / float(COLUMNS)))
    var sheet := Image.create(COLUMNS * CELL, rows * CELL, false, Image.FORMAT_RGBA8)
    sheet.fill(Color(0.12, 0.12, 0.14))
    for i in specs.size():
        var spec: Dictionary = specs[i]
        var origin := Vector2i((i %% COLUMNS) * CELL, (i / COLUMNS) * CELL)
        print("ART_START " + spec["id"])
        var image := Image.new()
        var tile: bool = spec["kind"] == "tile"
        var loaded := OK
        if spec.get("format", "svg") == "webp":
            var raw := Marshalls.base64_to_raw(FileAccess.get_file_as_string("res://art/%%s.webp.b64" %% spec["id"]))
            loaded = image.load_webp_from_buffer(raw)
            if loaded == OK:
                # Painted tiles cover a 2x2 cell like SVG tiles; sprites fill the cell.
                image.resize(64 if tile else 128, 64 if tile else 128, Image.INTERPOLATE_LANCZOS)
        else:
            loaded = image.load_svg_from_string(FileAccess.get_file_as_string("res://art/%%s.svg" %% spec["id"]), 1.0 if tile else 2.0)
        if loaded != OK:
            print("ART_FAIL " + spec["id"])
            continue
        image.convert(Image.FORMAT_RGBA8)
        var inner := origin + Vector2i(8, 8)
        if tile:
            for dx in 2:
                for dy in 2:
                    sheet.blit_rect(image, Rect2i(Vector2i.ZERO, image.get_size()), inner + Vector2i(dx * 64, dy * 64))
        else:
            for x in 8:
                for y in 8:
                    var shade := Color(0.55, 0.55, 0.58) if (x + y) %% 2 == 0 else Color(0.45, 0.45, 0.48)
                    sheet.fill_rect(Rect2i(inner + Vector2i(x * 16, y * 16), Vector2i(16, 16)), shade)
            sheet.blend_rect(image, Rect2i(Vector2i.ZERO, image.get_size()), inner)
        print("ART_OK " + spec["id"])
    sheet.save_png(OS.get_cmdline_user_args()[0])
    quit()
""" % {"cell": CELL, "columns": COLUMNS}


@dataclass
class SheetResult:
    png: bytes | None
    failed: list[str] = field(default_factory=list)  # assets Godot could not draw
    log_tail: str = ""


def contact_sheet(assets: list[dict]) -> SheetResult:
    """assets: [{"id", "kind", "svg" or "webp"}] in grid order (left to right, top to bottom)."""
    engine = godot.find_godot()
    if engine is None:
        return SheetResult(png=None, log_tail="Godot not found")
    with tempfile.TemporaryDirectory(prefix="kreator-art-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        (root / "art").mkdir()
        (root / "project.godot").write_text('config_version=5\n[application]\nconfig/name="art"\n', encoding="utf-8")
        (root / "render.gd").write_text(SHEET_SCRIPT, encoding="utf-8")
        for asset in assets:
            if asset.get("webp"):
                (root / "art" / f"{asset['id']}.webp.b64").write_text(asset["webp"], encoding="utf-8")
            else:
                (root / "art" / f"{asset['id']}.svg").write_text(asset["svg"], encoding="utf-8")
        (root / "assets.json").write_text(
            json.dumps([{"id": a["id"], "kind": a["kind"], "format": "webp" if a.get("webp") else "svg"} for a in assets]),
            encoding="utf-8",
        )
        out = root / "sheet.png"
        try:
            proc = subprocess.run(
                [str(engine), "--headless", "--path", str(root), "--script", "res://render.gd", "--", str(out)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            )
            log = (proc.stdout or "") + (proc.stderr or "")
        except subprocess.TimeoutExpired:
            return SheetResult(png=None, log_tail="Rendering timed out")
        started = re.findall(r"ART_START (\S+)", log)
        done = set(re.findall(r"ART_OK (\S+)", log))
        failed = sorted(set(re.findall(r"ART_FAIL (\S+)", log)) | {a for a in started if a not in done})
        return SheetResult(png=out.read_bytes() if out.exists() else None, failed=failed, log_tail=log[-2000:])


def sheet_layout(ids: list) -> list[list]:
    """The same left-to-right grid the sheet uses, for telling the critic what is where."""
    return [ids[i : i + COLUMNS] for i in range(0, len(ids), COLUMNS)]


PREVIEW_SCRIPT = (Path(__file__).parent / "preview.gd").read_text(encoding="utf-8")
WINDOW_TIMEOUT = 40
def _window_shots(engine: Path, project_dir: Path, shots: Path) -> None:
    """The real game in a small window (needs an awake display)."""
    proc = subprocess.Popen(
        [
            str(engine), "--path", str(project_dir), "--windowed", "--always-on-top", "--resolution", "1280x720",
            "--position", "60,60", "--", f"--screenshots={shots.as_posix()}",
        ],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        proc.wait(timeout=WINDOW_TIMEOUT)
    except subprocess.TimeoutExpired:
        godot._kill_tree(proc)
        proc.wait()


def _preview_shots(engine: Path, project_dir: Path, shots: Path) -> None:
    """Headless fallback: compose each level from the art on the CPU."""
    (project_dir / "preview.gd").write_text(PREVIEW_SCRIPT, encoding="utf-8")
    try:
        subprocess.run(
            [str(engine), "--headless", "--path", str(project_dir), "--script", "res://preview.gd", "--", shots.as_posix()],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )
    except subprocess.TimeoutExpired:
        pass


def screenshots(files: dict[str, str]) -> dict[str, bytes]:
    """Pictures of every level (plus the first at night): from the real game in a small window, or from
    the headless preview renderer if no window could be opened."""
    engine = godot.find_godot()
    if engine is None:
        return {}
    with tempfile.TemporaryDirectory(prefix="kreator-shots-", ignore_cleanup_errors=True) as tmp:
        project_dir = Path(tmp) / "project"
        shots = Path(tmp) / "shots"
        shots.mkdir()
        write_project(files, project_dir)
        # A small game window, even while nobody is at the PC: the hangs it used to cause came from the audio
        # driver (now off in every project), and only a real window can draw the 3D view.
        _window_shots(godot.find_godot_gui() or engine, project_dir, shots)
        if not list(shots.glob("*.jpg")):
            _preview_shots(engine, project_dir, shots)
        return {path.stem: path.read_bytes() for path in sorted(shots.glob("*.jpg"))}
