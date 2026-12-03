"""Runs Godot headless to check a generated project.

The project's smoke-test mode loads every level, fires every player ability, lets
enemies run their states, triggers the rule hooks and kills every enemy. Any parse
or runtime error Godot prints is collected and attributed to the file it came from.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.agents.code.project import write_project
from app.core.config import settings

REPO_ROOT = Path(__file__).resolve().parents[4]
SMOKE_TIMEOUT_SECONDS = 120

_ERROR_START = re.compile(r"^(?:SCRIPT ERROR|ERROR|USER SCRIPT ERROR|Parse Error):?\s*(.*)$")
_LOCATION = re.compile(r"res://([\w./-]+\.gd):(\d+)")


@dataclass
class EngineError:
    path: str | None  # project-relative script path, if Godot named one
    line: int | None
    message: str

    def render(self) -> str:
        where = f"{self.path}:{self.line}" if self.path else "engine"
        return f"{where}: {self.message}"


@dataclass
class SmokeResult:
    ran: bool
    passed: bool
    levels_ok: list[str] = field(default_factory=list)
    errors: list[EngineError] = field(default_factory=list)
    log_tail: str = ""

    def errors_for(self, path: str) -> list[str]:
        return [e.render() for e in self.errors if e.path == path]


def find_godot() -> Path | None:
    if settings.godot_path:
        path = Path(settings.godot_path)
        return path if path.exists() else None
    bundled = sorted((REPO_ROOT / "tools" / "godot").glob("Godot_v4*_console.exe"))
    if bundled:
        return bundled[-1]
    for name in ("godot4", "godot"):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def find_godot_gui() -> Path | None:
    """The windowed build, for opening the editor or playing (the console build is for headless checks)."""
    godot = find_godot()
    if godot is not None and godot.name.endswith("_console.exe"):
        windowed = godot.with_name(godot.name.replace("_console.exe", ".exe"))
        if windowed.exists():
            return windowed
    return godot


def launch(project_dir: Path, editor: bool) -> None:
    """Open the project in Godot on this machine, without waiting for it to close."""
    godot = find_godot_gui()
    if godot is None:
        raise FileNotFoundError("Godot is not installed.")
    args = [str(godot), "--path", str(project_dir)] + (["--editor"] if editor else [])
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(args, creationflags=flags, close_fds=True)


@lru_cache(maxsize=1)
def engine_version() -> str:
    """e.g. '4.7.2'; falls back to '4.3' when Godot isn't available."""
    godot = find_godot()
    if godot is None:
        return "4.3"
    try:
        out = subprocess.run([str(godot), "--version"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return "4.3"
    match = re.match(r"(\d+\.\d+(?:\.\d+)?)", out.strip())
    return match.group(1) if match else "4.3"


# Follow-on errors Godot prints after a script failed to compile; the parse error is the real one.
_CONSEQUENCES = ("Failed to load script", "Could not use script", "Nonexistent function 'new' in base 'GDScript'")
_SCRIPT_PATH = re.compile(r"res://([\w./-]+\.gd)")


def parse_errors(log: str) -> list[EngineError]:
    """Pull each error with the script it belongs to.

    An error's block runs until the next error. It is attributed to the first
    game/ script in its backtrace, so an error raised inside the framework while
    running agent code is blamed on the agent's file.
    """
    blocks: list[list[str]] = []
    for line in log.splitlines():
        if _ERROR_START.match(line.strip()):
            blocks.append([line.strip()])
        elif blocks and line.startswith((" ", "\t")):
            blocks[-1].append(line.strip())

    errors: list[EngineError] = []
    for block in blocks:
        message = _ERROR_START.match(block[0]).group(1).strip()
        located = [m for text in block for m in _LOCATION.finditer(text)]
        game = [m for m in located if m.group(1).startswith("game/")]
        location = (game or located or [None])[0]
        path = location.group(1) if location else None
        line_no = int(location.group(2)) if location else None
        if path is None and (named := _SCRIPT_PATH.search(message)):
            path = named.group(1)
        error = EngineError(path=path, line=line_no, message=message[:400])
        if error not in errors:
            errors.append(error)

    if any(e.message.startswith("Parse Error") for e in errors):
        errors = [e for e in errors if not any(c in e.message for c in _CONSEQUENCES)]
    return errors


def unfinishable_levels(log: str, files: dict[str, str] | None = None) -> list[EngineError]:
    """Levels the automatic play-through couldn't finish; these are rule bugs, so blame game/rules.gd."""
    available: dict[str, dict] = {}
    try:
        world = json.loads((files or {}).get("data/world.json", "{}"))
        available = {level["id"]: level.get("available_items", {}) for level in world.get("levels", [])}
    except (json.JSONDecodeError, KeyError, TypeError):
        pass
    errors = []
    for raw in re.findall(r"SMOKE_UNFINISHABLE (\{.*\})", log):
        try:
            report = json.loads(raw)
        except json.JSONDecodeError:
            continue
        parts = []
        if report.get("incomplete"):
            parts.append(f"these objectives never completed: {report['incomplete']}")
        if report.get("blocked_exits"):
            parts.append(f"can_exit() still returned false for exits to {report['blocked_exits']}")
        errors.append(
            EngineError(
                path="game/rules.gd",
                line=None,
                message=(
                    f"Level '{report.get('level')}' can't be finished. A play-through collected every item, reached "
                    "every objective marker, entered every zone, talked to every NPC, killed every enemy and let "
                    f"20 minutes pass, but {' and '.join(parts)}. Complete objectives from the hooks those actions "
                    "trigger (use set_objectives() with texts you can complete), and only block exits on goals "
                    "that can be met."
                    + (
                        f" This level only holds these items: {json.dumps(available[report['level']])}."
                        if report.get("level") in available
                        else ""
                    )
                ),
            )
        )
    return errors


PLAYTEST_TIMEOUT_SECONDS = 180


@dataclass
class PlaytestResult:
    ran: bool
    finished: bool = False
    levels: list[dict] = field(default_factory=list)  # one bot report per level
    errors: list[EngineError] = field(default_factory=list)
    log_tail: str = ""


def _run(files: dict[str, str], user_args: list[str], engine_args: list[str], timeout: int) -> str | None:
    """Run the project headless and return its log (None when Godot isn't installed)."""
    godot = find_godot()
    if godot is None:
        return None
    with tempfile.TemporaryDirectory(prefix="kreator-godot-", ignore_cleanup_errors=True) as tmp:
        project_dir = Path(tmp) / "project"
        write_project(files, project_dir)
        proc = subprocess.Popen(
            [str(godot), "--headless", *engine_args, "--path", str(project_dir), "--", *user_args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            out, err = proc.communicate(timeout=timeout)
            return (out or "") + "\n" + (err or "")
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            out, err = proc.communicate()
            return (out or "") + "\n" + (err or "") + "\nERROR: The run timed out."


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill Godot and its children (the Windows console build runs the engine as a child process)."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()


def playtest(files: dict[str, str]) -> PlaytestResult:
    """Let the bot play every level as fast as the CPU allows (fixed 60 fps simulation)."""
    log = _run(files, ["--playtest"], ["--fixed-fps", "60"], PLAYTEST_TIMEOUT_SECONDS)
    if log is None:
        return PlaytestResult(ran=False, log_tail="Godot not found; play-test skipped.")
    levels = []
    for raw in re.findall(r"PLAYTEST_LEVEL (\{.*\})", log):
        try:
            levels.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return PlaytestResult(
        ran=True,
        finished="PLAYTEST_DONE" in log,
        levels=levels,
        errors=parse_errors(log),
        log_tail="\n".join(log.strip().splitlines()[-40:]),
    )


TRAILER_FPS = 30


def record_trailer(files: dict[str, str], target: Path, seconds: int = 40) -> Path | None:
    """A gameplay trailer: the play-test bot plays with the full look on while Godot's movie maker records
    every frame (it needs a real window); then it is converted to an MP4 that plays anywhere."""
    engine = find_godot_gui()
    if engine is None:
        return None
    from app.agents.code.project import write_project

    with tempfile.TemporaryDirectory(prefix="kreator-trailer-", ignore_cleanup_errors=True) as tmp:
        project_dir = Path(tmp) / "project"
        write_project(files, project_dir)
        raw = Path(tmp) / "trailer.avi"
        proc = subprocess.Popen(
            [str(engine), "--path", str(project_dir), "--windowed", "--resolution", "1280x720",
             "--write-movie", str(raw), "--fixed-fps", str(TRAILER_FPS), "--quit-after", str(seconds * TRAILER_FPS),
             "--", "--playtest", "--showcase"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            proc.wait(timeout=seconds * 8 + 60)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            proc.wait()
        if not raw.exists() or raw.stat().st_size < 10_000:
            return None
        import imageio_ffmpeg

        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(raw), "-c:v", "libx264",
             "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "22", "-movflags", "+faststart", str(target)],
            check=False, timeout=600,
        )
    return target if target.exists() and target.stat().st_size > 10_000 else None


def smoke_test(files: dict[str, str], level_count: int) -> SmokeResult:
    log = _run(files, ["--smoke-test"], [], SMOKE_TIMEOUT_SECONDS)
    if log is None:
        return SmokeResult(ran=False, passed=False, log_tail="Godot not found; engine check skipped.")

    levels_ok = re.findall(r"SMOKE_LEVEL_OK (\S+)", log)
    errors = parse_errors(log) + unfinishable_levels(log, files)
    finished = "SMOKE_TEST_DONE" in log
    return SmokeResult(
        ran=True,
        passed=finished and not errors and len(levels_ok) == level_count,
        levels_ok=levels_ok,
        errors=errors,
        log_tail="\n".join(log.strip().splitlines()[-40:]),
    )
