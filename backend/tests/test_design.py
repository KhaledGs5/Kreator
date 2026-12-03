"""World & characters workflow tests with a fake LLM."""

import re

import pytest
from pydantic import ValidationError

from app.agents.design import agents as A
from app.agents.design import schemas as D
from app.llm.router import LLMResult, router
from tests.test_generation import CANNED as GDD_CANNED
from tests.test_generation import PAYLOAD

LEVEL_IDS = ["downtown", "hospital", "harbor"]

DESIGN_CANNED = {
    D.WorldPlan: {
        "world_structure": "Linear chain of districts.",
        "navigation": "Reach the exit to unlock the next district.",
        "levels": [
            {
                "id": level_id,
                "name": level_id.title(),
                "purpose": "Teach scavenging.",
                "theme": "Ruined streets.",
                "difficulty": i + 1,
                "unlock": "Finish the previous level.",
                "connects_to": LEVEL_IDS[i + 1 : i + 2],
                "key_features": ["Barricades", "Loot"],
            }
            for i, level_id in enumerate(LEVEL_IDS)
        ],
    },
    D.CharacterRoster: {
        "player": {"id": "alex", "name": "Alex", "concept": "A survivor."},
        "enemies": [
            {"id": "walker", "name": "Walker", "concept": "Slow zombie."},
            {"id": "brute", "name": "Brute", "concept": "Big zombie."},
        ],
        "npcs": [{"id": "lena", "name": "Dr. Lena", "concept": "A scientist."}],
    },
    D.PlayerCharacter: {
        "id": "alex",
        "name": "Alex",
        "description": "A survivor.",
        "appearance": "Hoodie.",
        "stats": [{"name": n, "value": 10, "description": "x"} for n in ("health", "speed", "stamina")],
        "abilities": [
            {"id": "swing", "name": "Swing", "description": "Melee.", "input": "LMB", "cooldown_seconds": 0.5, "cost": "none"},
            {"id": "build", "name": "Build", "description": "Place wall.", "input": "B", "cooldown_seconds": 1, "cost": "1 wood"},
        ],
        "starting_inventory": ["Bat"],
        "animations": ["idle", "walk", "attack"],
    },
    D.EnemyRoster: {
        "enemies": [
            {
                "id": enemy_id,
                "name": enemy_id.title(),
                "description": "Zombie.",
                "appearance": "Rotten.",
                "health": 30,
                "speed": 1.5,
                "behavior": "Chases noise.",
                "ai_states": ["idle", "chase"],
                "attacks": [{"name": "Bite", "description": "Bites.", "damage": 5}],
                "weaknesses": [],
                "drops": [],
                "animations": ["walk", "attack"],
            }
            for enemy_id in ("walker", "brute")
        ]
    },
    D.NpcRoster: {
        "npcs": [
            {
                "id": "lena",
                "name": "Dr. Lena",
                "role": "Scientist",
                "appearance": "Lab coat.",
                "personality": "Calm.",
                "dialogue": ["Stay safe.", "I need samples."],
                "interactions": ["Trade samples"],
            }
        ]
    },
    D.DesignReview: {
        "score": 8,
        "summary": "Good.",
        "strengths": ["Clear ramp"],
        "issues": [
            {"target": "enemies", "problem": "Brute too weak.", "fix": "Raise health."},
            {"target": "downtown", "problem": "No resources.", "fix": "Add wood."},
            {"target": "nonsense", "problem": "Ignored.", "fix": "Ignored."},
        ],
    },
}


def level_spec(level_id: str) -> dict:
    return {
        "id": level_id,
        "name": level_id.title(),
        "summary": "Survive.",
        "grid_width": 32,
        "grid_height": 20,
        "lighting": "Dusk",
        "music_mood": "Tense",
        "zones": [
            {"id": "street", "name": "Street", "type": "street", "x": 0, "y": 8, "w": 32, "h": 4},
            {"id": "shop", "name": "Shop", "type": "building", "x": 2, "y": 2, "w": 6, "h": 5},
            {"id": "safe", "name": "Safe house", "type": "safe_zone", "x": 24, "y": 13, "w": 6, "h": 5},
        ],
        "placements": [
            {"kind": "player_spawn", "ref": "alex", "x": 1, "y": 9},
            {"kind": "enemy_spawn", "ref": "walker", "x": 15, "y": 9},
            {"kind": "item", "ref": "Wood", "x": 4, "y": 4},
            {"kind": "exit", "ref": "end", "x": 31, "y": 10},
        ],
        "objectives": ["Reach the safe house"],
        "pacing": "Calm start, horde at the end.",
    }


@pytest.fixture
def fake_llm(monkeypatch):
    calls: list[type] = []

    async def complete_json(role, system, user, schema, check=None, **kwargs):
        calls.append(schema)
        if schema is D.LevelSpec:
            level_id = re.search(r"Use id '([a-z_]+)'", user).group(1)
            value = schema.model_validate(level_spec(level_id))
        else:
            value = schema.model_validate({**GDD_CANNED, **DESIGN_CANNED}[schema])
        problem = check(value) if check else None
        assert problem is None, problem
        return LLMResult(value, "fake", f"fake-{role}", 1, 100)

    monkeypatch.setattr(router, "complete_json", complete_json)
    monkeypatch.setattr(router, "is_configured", lambda: True)
    return calls


def test_design_requires_gdd(client, fake_llm):
    project = client.post("/api/v1/projects", json=PAYLOAD).json()
    response = client.post(f"/api/v1/projects/{project['id']}/design")
    assert response.status_code == 409


def test_design_builds_world_and_characters(client, fake_llm):
    project = client.post("/api/v1/projects", json=PAYLOAD).json()
    base = f"/api/v1/projects/{project['id']}"
    client.post(f"{base}/generate")
    fake_llm.clear()

    response = client.post(f"{base}/design")
    assert response.status_code == 202
    assert response.json()["kind"] == "design"

    run = client.get(f"{base}/runs/latest").json()
    assert run["status"] == "completed", run
    assert all(t["status"] == "completed" for t in run["tasks"]), run["tasks"]
    # Level tasks are renamed once the World Architect has named the levels.
    assert run["tasks"][2]["label"] == "Level 1: Downtown"

    world = client.get(f"{base}/world").json()
    content = world["content"]
    assert world["kind"] == "world" and world["version"] == 1
    assert content["gdd_version"] == 1
    assert [level["id"] for level in content["world"]["levels"]] == LEVEL_IDS
    assert content["world"]["levels"][0]["layout"]["grid_width"] == 32
    assert [e["id"] for e in content["characters"]["enemies"]] == ["walker", "brute"]
    assert sorted(content["revised"]) == ["downtown", "enemies"]

    # 2 leads + 3 levels + player + enemies + npcs + critic + 2 revisions
    assert len(fake_llm) == 11
    assert client.get(base).json()["status"] == "designed"
    # The GDD is untouched and still served separately.
    assert client.get(f"{base}/gdd").json()["kind"] == "gdd"


def test_level_must_fit_grid():
    bad = level_spec("downtown")
    bad["zones"][0]["w"] = 40
    with pytest.raises(ValidationError, match="outside the grid"):
        D.LevelSpec.model_validate(bad)


def test_level_needs_one_player_spawn():
    bad = level_spec("downtown")
    bad["placements"][0]["kind"] = "item"
    with pytest.raises(ValidationError, match="exactly one player_spawn"):
        D.LevelSpec.model_validate(bad)


def test_level_check_rejects_unknown_enemy():
    plan = D.WorldPlan.model_validate(DESIGN_CANNED[D.WorldPlan])
    roster = D.CharacterRoster.model_validate(DESIGN_CANNED[D.CharacterRoster])
    spec = D.LevelSpec.model_validate(level_spec("downtown"))
    spec.placements[1].ref = "dragon"
    problem = A.level_check(plan.levels[0], roster)(spec)
    assert problem and "dragon" in problem


def test_world_plan_rejects_unknown_connection():
    bad = {**DESIGN_CANNED[D.WorldPlan]}
    bad["levels"] = [dict(level) for level in bad["levels"]]
    bad["levels"][0]["connects_to"] = ["moon_base"]
    with pytest.raises(ValidationError, match="unknown level ids"):
        D.WorldPlan.model_validate(bad)
