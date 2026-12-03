"""Static checks for agent-written GDScript, run before the engine sees it.

Small models often mix Godot 3 and Godot 4 syntax and forget required functions.
These checks catch that instantly, so the model can fix it in the same call.
"""

import re

# (pattern, message) for Godot 3 constructs that don't exist in Godot 4.
GODOT3_PATTERNS: list[tuple[str, str]] = [
    (r"^\s*onready\s+var\b", "use '@onready var' (Godot 4), not 'onready var'"),
    (r"^\s*export(\s*\(|\s+var\b)", "use '@export var' (Godot 4), not 'export var'"),
    (r"^\s*tool\s*$", "use '@tool' (Godot 4), not 'tool'"),
    (r"\byield\s*\(", "use 'await' (Godot 4), not yield()"),
    (r"\bKinematicBody2D\b", "KinematicBody2D is CharacterBody2D in Godot 4"),
    (r"\bmove_and_slide\s*\(\s*[^)\s]", "in Godot 4 move_and_slide() takes no arguments; set velocity first"),
    (r"\.instance\s*\(", "use .instantiate() (Godot 4), not .instance()"),
    (r"\bconnect\s*\(\s*\"[^\"]+\"\s*,\s*self\s*,", "use signal.connect(callable) (Godot 4), e.g. timeout.connect(_on_timeout)"),
    (r"\brand_range\s*\(", "use randf_range() (Godot 4), not rand_range()"),
    (r"\bdeg2rad\s*\(|\brad2deg\s*\(", "use deg_to_rad()/rad_to_deg() (Godot 4)"),
    (r"\bstepify\s*\(", "use snapped() (Godot 4), not stepify()"),
    (r"\bchange_scene\s*\(", "use change_scene_to_file() (Godot 4)"),
    (r"\bOS\.get_ticks_msec\s*\(", "use Time.get_ticks_msec() (Godot 4)"),
    (r"\bPool(String|Int|Real|Vector2|Color)Array\b", "Pool*Array types are Packed*Array in Godot 4"),
    (r"\bsetget\b", "setget was removed in Godot 4; use a plain variable"),
    (r"\.empty\s*\(\s*\)", "use .is_empty() (Godot 4), not .empty()"),
]

FORBIDDEN: list[tuple[str, str]] = [
    (r"^\s*class_name\b", "don't declare class_name"),
    (r"\bpreload\s*\(\s*\"res://(?!core/)", "only preload files under res://core/"),
    (r"\bget_node\s*\(|\$[A-Za-z_\"]", "don't use get_node() or $Node paths; this project builds nodes in code"),
    (r"\bOS\.(execute|shell_open)\b", "OS.execute/OS.shell_open are not allowed"),
    (
        r"^\s*(?!func\b)[^#]*\bon_(item_collected|enemy_killed|npc_talked|objective_reached|zone_entered|level_started)\s*\(",
        "don't call the on_* hooks yourself: the game calls them when the player really does something",
    ),
    (
        r"^\s*func\s+(take_damage|die|_ready|_physics_process|_draw)\s*\(",
        "don't override take_damage/die/_ready/_physics_process/_draw; the framework animates and draws through them",
    ),
]


def _strip_strings_and_comments(line: str) -> str:
    line = re.sub(r'"(?:\\.|[^"\\])*"', '""', line)
    line = re.sub(r"'(?:\\.|[^'\\])*'", "''", line)
    return line.split("#", 1)[0]


def lint_gdscript(code: str, extends: str, required_functions: list[str]) -> list[str]:
    """Return problems found in `code`; an empty list means it looks fine."""
    problems: list[str] = []
    lines = code.replace("\r\n", "\n").split("\n")

    first = next((l.strip() for l in lines if l.strip() and not l.strip().startswith("#")), "")
    expected = f'extends "{extends}"'
    if first != expected:
        problems.append(f"the first line must be exactly: {expected}")

    indents = set()
    for number, raw in enumerate(lines, start=1):
        leading = raw[: len(raw) - len(raw.lstrip(" \t"))]
        if leading:
            if " " in leading and "\t" in leading:
                problems.append(f"line {number}: mixes tabs and spaces in indentation")
            indents.add("tab" if "\t" in leading else "space")
        code_part = _strip_strings_and_comments(raw)
        for pattern, message in GODOT3_PATTERNS + FORBIDDEN:
            if re.search(pattern, code_part):
                problems.append(f"line {number}: {message}")
    if len(indents) > 1:
        problems.append("indent every line the same way (all tabs or all 4 spaces)")

    stripped = "\n".join(_strip_strings_and_comments(l) for l in lines)
    for opening, closing in ("()", "[]", "{}"):
        if stripped.count(opening) != stripped.count(closing):
            problems.append(f"unbalanced '{opening}' and '{closing}'")

    defined = set(re.findall(r"^func\s+(\w+)\s*\(", code, re.MULTILINE))
    for name in required_functions:
        if name not in defined:
            problems.append(f"define the function {name}()")
    duplicates = sorted({n for n in re.findall(r"^func\s+(\w+)\s*\(", code, re.MULTILINE) if
                         len(re.findall(rf"^func\s+{n}\s*\(", code, re.MULTILINE)) > 1})
    for name in duplicates:
        problems.append(f"function {name}() is defined more than once")

    return problems[:10]


def state_function(state: str) -> str:
    """'Chase player' -> '_state_chase_player'."""
    return "_state_" + (re.sub(r"[^a-z0-9]+", "_", state.lower()).strip("_") or "idle")
