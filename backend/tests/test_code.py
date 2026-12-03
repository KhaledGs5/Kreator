"""Code workflow tests: lint, input mapping, the pipeline (fake LLM + fake engine) and the real engine."""

import re

import pytest

from app.agents.code import agents as A
from app.agents.code import godot, project
from app.agents.code.lint import lint_gdscript, state_function
from app.llm.router import LLMResult, router
from tests.test_design import DESIGN_CANNED, LEVEL_IDS, level_spec
from tests.test_generation import CANNED as GDD_CANNED
from tests.test_generation import PAYLOAD

PLAYER_CODE = '''extends "res://core/player_base.gd"


func _setup() -> void:
    max_health = 100.0
    add_ability("swing", 0.5, 0.0)
    add_ability("build", 1.0, 0.0)


func _use_ability(id: String) -> void:
    match id:
        "swing":
            melee_attack(15.0)
        "build":
            place_block("wood")
'''

ENEMY_CODE = '''extends "res://core/enemy_base.gd"


func _setup() -> void:
    max_health = 30.0
    state = "idle"


func _state_idle(_delta: float) -> void:
    wander()
    if can_see_player():
        change_state("chase")


func _state_chase(_delta: float) -> void:
    chase_player()
    attack_player()
'''

RULES_CODE = '''extends "res://core/rules_base.gd"


func on_level_started(_level_id: String) -> void:
    say("Survive!")


func on_zone_entered(_zone_id: String, zone_type: String) -> void:
    if zone_type == "safe_zone":
        complete_objective("Reach the safe house")
'''


def gdd_content() -> dict:
    sections = {k.__name__.lower(): v for k, v in GDD_CANNED.items()}
    return {
        "concept": GDD_CANNED[next(k for k in GDD_CANNED if k.__name__ == "Concept")],
        "sections": {
            "gameplay": sections["gameplay"],
            "progression": sections["progression"],
            "narrative": sections["narrative"],
            "art_audio": sections["artaudio"],
            "technical": sections["technical"],
        },
    }


def world_content() -> dict:
    plan = DESIGN_CANNED[next(k for k in DESIGN_CANNED if k.__name__ == "WorldPlan")]
    characters = {k.__name__: v for k, v in DESIGN_CANNED.items()}
    return {
        "world": {
            "structure": plan["world_structure"],
            "navigation": plan["navigation"],
            "levels": [{**o, "layout": level_spec(o["id"])} for o in plan["levels"]],
        },
        "characters": {
            "player": characters["PlayerCharacter"],
            "enemies": characters["EnemyRoster"]["enemies"],
            "npcs": characters["NpcRoster"]["npcs"],
        },
    }


# ---------- Lint ----------

def test_lint_accepts_good_scripts():
    assert lint_gdscript(PLAYER_CODE, A.PLAYER_BASE, ["_setup", "_use_ability"]) == []
    assert lint_gdscript(ENEMY_CODE, A.ENEMY_BASE, ["_setup", "_state_idle", "_state_chase"]) == []


def test_lint_catches_godot3_and_missing_functions():
    bad = 'extends KinematicBody2D\nonready var x = 1\nfunc _setup():\n    yield(get_tree(), "idle_frame")\n'
    problems = " | ".join(lint_gdscript(bad, A.ENEMY_BASE, ["_setup", "_state_chase"]))
    assert "first line must be exactly" in problems
    assert "@onready" in problems
    assert "await" in problems
    assert "_state_chase()" in problems


def test_lint_ignores_patterns_inside_strings():
    code = 'extends "res://core/rules_base.gd"\n\n\nfunc on_level_started(_id: String) -> void:\n    say("yield(nothing)")\n'
    assert lint_gdscript(code, A.RULES_BASE, ["on_level_started"]) == []


def test_state_function_names():
    assert state_function("Chase player") == "_state_chase_player"
    assert A.enemy_states({"ai_states": ["idle", "attack", "dead"]}) == ["idle", "attack"]


def test_enemy_check_rejects_unknown_transition():
    enemy = {"ai_states": ["idle", "chase"]}
    code = ENEMY_CODE.replace('change_state("chase")', 'change_state("hunt")')
    assert "hunt" in A.enemy_check(enemy, [])(A.ScriptFile(code=code, notes=""))


def test_player_check_rejects_unknown_item():
    player = {"abilities": [{"id": "swing"}, {"id": "build"}]}
    problem = A.player_check(player, ["wood"])(A.ScriptFile(code=PLAYER_CODE.replace('"wood"', '"gold"'), notes=""))
    assert problem and "gold" in problem


# ---------- Input mapping ----------

def test_input_bindings_map_controls_and_avoid_conflicts():
    abilities = [
        {"id": "swing", "input": "Left Mouse Button"},
        {"id": "aim", "input": "RMB"},
        {"id": "light", "input": "F"},
        {"id": "dash", "input": "Space"},
        {"id": "strafe", "input": "W"},  # movement key: must be remapped
        {"id": "mystery", "input": "gesture"},
    ]
    actions, labels = project.input_bindings(abilities)
    by_action = {a["action"]: a["events"][0] for a in actions}
    assert by_action["ability_swing"] == {"type": "mouse", "button": 1}
    assert by_action["ability_aim"] == {"type": "mouse", "button": 2}
    assert by_action["ability_light"] == {"type": "key", "key": "F"}
    assert by_action["ability_dash"] == {"type": "key", "key": "Space"}
    assert by_action["ability_strafe"]["key"] not in ("W", "A", "S", "D")
    keys = [e["key"] for a in actions if a["action"].startswith("ability_") for e in a["events"] if e["type"] == "key"]
    assert len(keys) == len(set(keys))
    assert labels["swing"] == "Left click"


def test_item_names_are_normalized_and_counted():
    world = world_content()
    world["characters"]["enemies"][0]["drops"] = ["Wood", "Scrap Metal"]
    assert project.item_id("Scrap Metal") == "scrap_metal"
    assert "scrap_metal" in project.item_names(world) and "Wood" not in project.item_names(world)
    counts = project.items_in_level(world["world"]["levels"][0], world)
    assert counts["pickups"] == {"wood": 1}
    assert counts["enemy_drops_up_to"] == {"wood": 1, "scrap_metal": 1}


# ---------- Pipeline (fake LLM, fake engine) ----------

@pytest.fixture
def code_llm(monkeypatch):
    calls: list[str] = []
    canned = {**GDD_CANNED, **DESIGN_CANNED}

    async def complete_json(role, system, user, schema, check=None, **kwargs):
        if schema is A.ScriptFile:
            target = re.search(r"YOUR TASK\nWrite (game/[\w/]+\.gd)", user).group(1)
            calls.append(target)
            code = PLAYER_CODE if target == project.PLAYER_PATH else RULES_CODE if target == project.RULES_PATH else ENEMY_CODE
            value = A.ScriptFile(code=code, notes="ok")
        elif schema.__name__ == "LevelSpec":
            value = schema.model_validate(level_spec(re.search(r"Use id '([a-z_]+)'", user).group(1)))
        else:
            value = schema.model_validate(canned[schema])
        problem = check(value) if check else None
        assert problem is None, problem
        return LLMResult(value, "fake", "fake-model", 1, 50)

    monkeypatch.setattr(router, "complete_json", complete_json)
    monkeypatch.setattr(router, "is_configured", lambda: True)
    return calls


@pytest.fixture
def fake_engine(monkeypatch, tmp_path):
    runs: list[dict] = []

    def smoke(files, level_count):
        runs.append(files)
        if len(runs) == 1:
            return godot.SmokeResult(
                ran=True,
                passed=False,
                levels_ok=LEVEL_IDS[:1],
                errors=[godot.EngineError("game/rules.gd", 5, "Parse Error: oops")],
            )
        return godot.SmokeResult(ran=True, passed=True, levels_ok=LEVEL_IDS)

    monkeypatch.setattr(godot, "smoke_test", smoke)
    monkeypatch.setattr(godot, "engine_version", lambda: "4.7.2")
    monkeypatch.setattr("app.agents.code.pipeline.GENERATED_DIR", tmp_path)
    return runs


def _designed_project(client) -> str:
    created = client.post("/api/v1/projects", json=PAYLOAD).json()
    base = f"/api/v1/projects/{created['id']}"
    assert client.post(f"{base}/generate").status_code == 202
    assert client.post(f"{base}/design").status_code == 202
    return base


def test_code_requires_world(client, code_llm):
    created = client.post("/api/v1/projects", json=PAYLOAD).json()
    assert client.post(f"/api/v1/projects/{created['id']}/code").status_code == 409


def test_code_requires_godot_engine(client, code_llm):
    created = client.post("/api/v1/projects", json={**PAYLOAD, "game_engine": "unity"}).json()
    response = client.post(f"/api/v1/projects/{created['id']}/code")
    assert response.status_code == 409 and "Godot" in response.json()["detail"]


def test_code_pipeline_builds_checks_and_fixes(client, code_llm, fake_engine, tmp_path):
    base = _designed_project(client)
    code_llm.clear()

    assert client.post(f"{base}/code").status_code == 202
    run = client.get(f"{base}/runs/latest").json()
    assert run["status"] == "completed", run
    assert [t["key"] for t in run["tasks"]] == [
        "player", "enemy_walker", "enemy_brute", "rules", "engine_check", "fix", "package"
    ]
    assert all(t["status"] == "completed" for t in run["tasks"])

    # 4 scripts written, then only the file with an engine error was sent back for a fix.
    assert sorted(code_llm) == sorted(
        ["game/player.gd", "game/enemies/walker.gd", "game/enemies/brute.gd", "game/rules.gd", "game/rules.gd"]
    )
    assert len(fake_engine) == 2

    code = client.get(f"{base}/code").json()
    content = code["content"]
    assert content["check"]["passed"] is True and content["check"]["fix_rounds"] == 1
    assert "project.godot" in content["files"] and "core/level.gd" in content["files"]
    assert content["files"]["game/player.gd"] == PLAYER_CODE
    assert client.get(base).json()["status"] == "generated"
    assert (tmp_path / content["output_dir"].split("\\")[-1].split("/")[-1] / "project.godot").exists()

    download = client.get(f"{base}/code/download")
    assert download.status_code == 200 and download.headers["content-type"] == "application/zip"


# ---------- Real engine ----------

@pytest.mark.skipif(godot.find_godot() is None, reason="Godot not installed")
def test_templates_pass_real_smoke_test():
    world = world_content()
    scripts = {project.PLAYER_PATH: PLAYER_CODE, project.RULES_PATH: RULES_CODE}
    for enemy in world["characters"]["enemies"]:
        scripts[project.enemy_path(enemy["id"])] = ENEMY_CODE
    files = project.assemble(gdd_content(), world, scripts, godot.engine_version())
    result = godot.smoke_test(files, len(LEVEL_IDS))
    assert result.passed, [e.render() for e in result.errors] or result.log_tail


@pytest.mark.skipif(godot.find_godot() is None, reason="Godot not installed")
def test_real_engine_errors_are_attributed_to_the_agent_file():
    world = world_content()
    broken = ENEMY_CODE + "\n\nfunc _state_extra(_delta: float) -> void:\n    explode_everything()\n"
    scripts = {project.PLAYER_PATH: PLAYER_CODE, project.RULES_PATH: RULES_CODE}
    for enemy in world["characters"]["enemies"]:
        scripts[project.enemy_path(enemy["id"])] = broken if enemy["id"] == "walker" else ENEMY_CODE
    result = godot.smoke_test(project.assemble(gdd_content(), world, scripts, "4.7.2"), len(LEVEL_IDS))
    assert not result.passed
    assert result.errors_for("game/enemies/walker.gd")
    assert not result.errors_for("core/game_state.gd")


@pytest.mark.skipif(godot.find_godot() is None, reason="Godot not installed")
def test_real_play_through_catches_unwinnable_rules():
    world = world_content()
    locked = RULES_CODE + '\n\nfunc can_exit(_target: String) -> bool:\n    return item_count("Wood") > 99\n'
    scripts = {project.PLAYER_PATH: PLAYER_CODE, project.RULES_PATH: locked}
    for enemy in world["characters"]["enemies"]:
        scripts[project.enemy_path(enemy["id"])] = ENEMY_CODE
    result = godot.smoke_test(project.assemble(gdd_content(), world, scripts, "4.7.2"), len(LEVEL_IDS))
    assert not result.passed
    problems = " ".join(result.errors_for("game/rules.gd"))
    assert "can't be finished" in problems and "can_exit()" in problems