"""Change requests: plan → apply → undo, with a fake LLM and a fake engine."""

import ast
import re

import pytest

from app.agents.change import router as R
from app.agents.code import agents as CA
from app.agents.code import godot, project
from app.agents.design import schemas as D
from app.llm.router import LLMResult, router
from tests.test_code import ENEMY_CODE, PLAYER_CODE, RULES_CODE
from tests.test_design import DESIGN_CANNED, LEVEL_IDS, level_spec
from tests.test_generation import CANNED as GDD_CANNED
from tests.test_generation import PAYLOAD

PLAN = {
    "understood": True,
    "summary": "Brutes get tougher.",
    "question": "",
    "tasks": [
        {"target": "char.enemy:brute", "action": "edit", "instruction": "Raise brute health to 99."},
        {"target": "code.enemy:brute", "action": "edit", "instruction": "Set max_health to 99."},
        {"target": "gdd.progression", "action": "edit", "instruction": "Mention tougher brutes in the difficulty curve."},
    ],
}


@pytest.fixture
def world_llm(monkeypatch):
    """Answers every agent; change prompts get visibly changed answers."""
    calls: list[str] = []
    canned = {**GDD_CANNED, **DESIGN_CANNED}
    state = {"plan": PLAN}

    async def complete_json(role, system, user, schema, check=None, **kwargs):
        changing = "CHANGE REQUEST" in user
        if schema is R.ChangePlan:
            calls.append("router")
            value = R.ChangePlan.model_validate(state["plan"])
        elif schema is CA.ScriptFile:
            target = re.search(r"YOUR TASK\nWrite (game/[\w/]+\.gd)", user).group(1)
            code = PLAYER_CODE if target == project.PLAYER_PATH else RULES_CODE if target == project.RULES_PATH else ENEMY_CODE
            if changing:
                calls.append(f"code:{target}")
                code = code.replace("max_health = 30.0", "max_health = 99.0")
            value = CA.ScriptFile(code=code, notes="ok")
        elif schema.__name__ == "LevelSpec":
            spec = level_spec(re.search(r"Use id '([a-z_]+)'", user).group(1))
            if "walker" not in user:  # follow the roster it was given
                spec["placements"] = [dict(p, ref="brute") if p["ref"] == "walker" else p for p in spec["placements"]]
            value = schema.model_validate(spec)
        elif schema is D.LevelOutline:
            calls.append("new:level")
            new_id = re.search(r"new level with id '([a-z_]+)'", user).group(1)
            value = D.LevelOutline.model_validate(dict(DESIGN_CANNED[D.WorldPlan]["levels"][0], id=new_id, connects_to=[]))
        elif schema in (D.EnemyRoster, D.NpcRoster) and changing:
            field = "enemies" if schema is D.EnemyRoster else "npcs"
            ids = ast.literal_eval(re.search(r"using exactly these ids: (\[[^\]]*\])", user).group(1))
            known = {e["id"]: e for e in canned[schema][field]}
            data = {field: [dict(known.get(i, canned[schema][field][0]), id=i) for i in ids]}
            if schema is D.EnemyRoster:
                data["enemies"] = [dict(e, health=99) if e["id"] == "brute" else e for e in data["enemies"]]
            calls.append(f"revise:{schema.__name__}")
            value = schema.model_validate(data)
        else:
            data = canned[schema]
            if changing:
                calls.append(f"revise:{schema.__name__}")
                if schema.__name__ == "Progression":
                    data = dict(data, difficulty_curve="Brutes are much tougher.")
            value = schema.model_validate(data)
        problem = check(value) if check else None
        assert problem is None, problem
        return LLMResult(value, "fake", "fake-model", 1, 10)

    monkeypatch.setattr(router, "complete_json", complete_json)
    monkeypatch.setattr(router, "is_configured", lambda: True)
    monkeypatch.setattr(godot, "engine_version", lambda: "4.7.2")
    monkeypatch.setattr(godot, "smoke_test", lambda files, n: godot.SmokeResult(ran=True, passed=True, levels_ok=LEVEL_IDS))
    return calls, state


@pytest.fixture
def game(client, world_llm, monkeypatch, tmp_path):
    monkeypatch.setattr("app.agents.code.pipeline.GENERATED_DIR", tmp_path)
    created = client.post("/api/v1/projects", json=PAYLOAD).json()
    base = f"/api/v1/projects/{created['id']}"
    for step in ("generate", "design", "code"):
        assert client.post(f"{base}/{step}").status_code == 202
        assert client.get(f"{base}/runs/latest").json()["status"] == "completed"
    world_llm[0].clear()
    return base


def _versions(client, base):
    return {k: client.get(f"{base}/{k}").json()["version"] for k in ("gdd", "world", "code")}


def test_plan_apply_and_undo(client, game, world_llm):
    calls, _ = world_llm
    before = _versions(client, game)

    change = client.post(f"{game}/changes", json={"request": "Make brutes tougher"}).json()
    change = next(c for c in client.get(f"{game}/changes").json() if c["id"] == change["id"])
    assert change["status"] == "proposed"
    assert [t["agent"] for t in change["plan"]["tasks"]] == ["Enemy Designer", "Enemy Programmer", "Progression Agent"]
    assert change["base_versions"] == before
    assert _versions(client, game) == before  # planning changes nothing

    assert client.post(f"{game}/changes/{change['id']}/apply").status_code == 202
    run = client.get(f"{game}/runs/latest").json()
    assert run["status"] == "completed", run
    # Design first, then world, then code; then the check and the save.
    assert [t["phase"] for t in run["tasks"]] == ["gdd", "world", "code", "verify", "merge"]
    assert calls == ["router", "revise:Progression", "revise:EnemyRoster", "code:game/enemies/brute.gd"]

    applied = next(c for c in client.get(f"{game}/changes").json() if c["id"] == change["id"])
    assert applied["status"] == "applied"
    after = _versions(client, game)
    assert after == {k: v + 1 for k, v in before.items()}
    world = client.get(f"{game}/world").json()["content"]
    assert next(e for e in world["characters"]["enemies"] if e["id"] == "brute")["health"] == 99
    code = client.get(f"{game}/code").json()["content"]["files"]
    assert "max_health = 99.0" in code["game/enemies/brute.gd"]
    assert "max_health = 30.0" in code["game/enemies/walker.gd"]  # untouched
    assert "Brutes are much tougher" in client.get(f"{game}/gdd").json()["content"]["sections"]["progression"]["difficulty_curve"]

    undone = client.post(f"{game}/changes/{change['id']}/undo").json()
    assert undone["status"] == "undone"
    world = client.get(f"{game}/world").json()["content"]
    assert next(e for e in world["characters"]["enemies"] if e["id"] == "brute")["health"] == 30
    assert "max_health = 30.0" in client.get(f"{game}/code").json()["content"]["files"]["game/enemies/brute.gd"]
    assert client.post(f"{game}/changes/{change['id']}/undo").status_code == 409


def _change(client, base, change_id):
    return next(c for c in client.get(f"{base}/changes").json() if c["id"] == change_id)


def test_stale_plan_is_planned_again_and_applied(client, game, world_llm):
    calls, _ = world_llm
    change = client.post(f"{game}/changes", json={"request": "Make brutes tougher"}).json()
    assert client.post(f"{game}/generate").status_code == 202  # the GDD moves on
    calls.clear()
    client.post(f"{game}/changes/{change['id']}/apply")
    applied = _change(client, game, change["id"])
    assert applied["status"] == "applied", applied
    assert applied["auto_apply"] and calls[0] == "router"  # planned again against the new GDD
    assert applied["base_versions"]["gdd"] == client.get(f"{game}/gdd").json()["version"] - 1


def test_changes_queue_while_busy(client, game, monkeypatch):
    from app.services.change_service import change_service

    real_busy, busy = change_service.busy, {"on": True}
    monkeypatch.setattr(change_service, "busy", lambda db, project_id: busy["on"] or real_busy(db, project_id))
    first = client.post(f"{game}/changes", json={"request": "Make brutes tougher"}).json()
    second = client.post(f"{game}/changes", json={"request": "Make brutes tougher again"}).json()
    assert first["status"] == second["status"] == "queued" and first["queued_action"] == "plan"
    busy["on"] = False
    # Any run ending starts the queue; each finished change starts the next.
    assert client.post(f"{game}/generate").status_code == 202
    assert _change(client, game, first["id"])["status"] == "proposed"
    assert _change(client, game, second["id"])["status"] == "proposed"


def test_create_and_delete_levels_and_enemies(client, game, world_llm):
    world_llm[1]["plan"] = {
        "understood": True,
        "summary": "A spitter, a rooftop finale, no hospital, no walkers.",
        "question": "",
        "tasks": [
            {"target": "char.enemy:spitter", "action": "create", "instruction": "A zombie that spits acid."},
            {"target": "char.enemy:walker", "action": "delete", "instruction": "Remove walkers."},
            {"target": "world.level:rooftops", "action": "create", "instruction": "A rooftop finale."},
            {"target": "world.level:hospital", "action": "delete", "instruction": "Cut the hospital."},
        ],
    }
    change = client.post(f"{game}/changes", json={"request": "Rework the game"}).json()
    change = _change(client, game, change["id"])
    assert [t["action"] for t in change["plan"]["tasks"]] == ["create", "delete", "create", "delete"]
    client.post(f"{game}/changes/{change['id']}/apply")
    applied = _change(client, game, change["id"])
    assert applied["status"] == "applied", applied

    world = client.get(f"{game}/world").json()["content"]
    levels = world["world"]["levels"]
    assert [l["id"] for l in levels] == ["downtown", "harbor", "rooftops"]
    assert levels[0]["connects_to"] == ["harbor"]  # routed past the deleted hospital
    assert "rooftops" in levels[1]["connects_to"]
    assert any(p["kind"] == "exit" and p["ref"] == "rooftops" for p in levels[1]["layout"]["placements"])
    assert {e["id"] for e in world["characters"]["enemies"]} == {"brute", "spitter"}
    assert not any(p["ref"] == "walker" for l in levels for p in l["layout"]["placements"])

    code = client.get(f"{game}/code").json()["content"]["files"]
    assert "game/enemies/spitter.gd" in code and "game/enemies/walker.gd" not in code
    assert "wrote game/enemies/spitter.gd" in applied["result"]["auto"]


def test_undo_an_older_change_plans_a_reversal(client, game, world_llm):
    _, state = world_llm
    older = client.post(f"{game}/changes", json={"request": "Make brutes tougher"}).json()
    client.post(f"{game}/changes/{older['id']}/apply")
    state["plan"] = {
        "understood": True, "summary": "Curve tweak.", "question": "",
        "tasks": [{"target": "gdd.progression", "action": "edit", "instruction": "Tweak the curve."}],
    }
    newer = client.post(f"{game}/changes", json={"request": "Tweak the curve"}).json()
    client.post(f"{game}/changes/{newer['id']}/apply")
    assert _change(client, game, newer["id"])["status"] == "applied"

    state["plan"] = {
        "understood": True, "summary": "Brutes back to normal.", "question": "",
        "tasks": [{"target": "code.enemy:brute", "action": "edit", "instruction": "Set max_health back to 30."}],
    }
    revert = client.post(f"{game}/changes/{older['id']}/undo").json()
    assert revert["revert_of"] == older["id"] and revert["id"] != older["id"]
    revert = _change(client, game, revert["id"])
    assert revert["status"] == "applied", revert  # planned and applied automatically
    assert _change(client, game, older["id"])["status"] == "reverted"
    assert _change(client, game, newer["id"])["status"] == "applied"  # later work kept
    assert client.post(f"{game}/changes/{older['id']}/undo").status_code == 409


def test_unclear_request_cannot_be_applied(client, game, world_llm):
    world_llm[1]["plan"] = {"understood": False, "summary": "", "question": "Which part do you mean? Not sure.", "tasks": []}
    change = client.post(f"{game}/changes", json={"request": "Make it better"}).json()
    change = next(c for c in client.get(f"{game}/changes").json() if c["id"] == change["id"])
    assert change["status"] == "unclear" and "Not sure" in change["plan"]["question"]
    assert client.post(f"{game}/changes/{change['id']}/apply").status_code == 409
    assert client.post(f"{game}/changes/{change['id']}/discard").json()["status"] == "discarded"


def test_change_that_breaks_the_game_saves_nothing(client, game, monkeypatch):
    before = _versions(client, game)
    broken = godot.SmokeResult(ran=True, passed=False, errors=[godot.EngineError("core/level.gd", 1, "boom")])
    monkeypatch.setattr(godot, "smoke_test", lambda files, n: broken)
    change = client.post(f"{game}/changes", json={"request": "Make brutes tougher"}).json()
    client.post(f"{game}/changes/{change['id']}/apply")
    failed = next(c for c in client.get(f"{game}/changes").json() if c["id"] == change["id"])
    assert failed["status"] == "failed" and "nothing was saved" in failed["error"]
    assert _versions(client, game) == before


def test_catalog_lists_owners():
    from tests.test_code import gdd_content, world_content

    keys = {t.key: t.agent for t in R.catalog({"gdd": gdd_content(), "world": world_content(), "code": {"files": {}}, "art": None})}
    assert keys["gdd.progression"] == "Progression Agent"
    assert keys["world.level:downtown"] == "Level Designer"
    assert keys["code.enemy:brute"] == "Enemy Programmer" and keys["code.rules"] == "Rules Programmer"
