"""GDD pipeline tests with a fake LLM, so they're fast and need no API keys."""

import pytest

from app.agents.gdd import schemas as S
from app.llm.router import LLMError, LLMResult, router

PAYLOAD = {
    "name": "Zombie Survival",
    "description": "A survival game in a zombie-infested city.",
    "genre": "survival",
    "game_engine": "godot",
    "platform": "desktop",
}

ITEM = {"name": "Thing", "description": "Does a thing."}

CANNED = {
    S.Concept: {
        "title": "Last Light",
        "tagline": "Survive the night.",
        "pitch": "Scavenge by day, defend by night.",
        "perspective": "2D top-down",
        "target_audience": "Survival fans",
        "core_fantasy": "Outlast the horde",
        "design_pillars": ["Tension", "Scarcity", "Building"],
        "setting": "A ruined city.",
        "unique_hook": "Nights get longer.",
    },
    S.Gameplay: {
        "core_loop": ["Scavenge", "Build", "Defend"],
        "mechanics": [ITEM, ITEM, ITEM],
        "controls": [{"action": "Move", "input": "WASD"}] * 3,
        "player_abilities": ["Shoot", "Build"],
    },
    S.Progression: {
        "session_structure": "One night per session.",
        "difficulty_curve": "More zombies each night.",
        "progression_systems": [ITEM, ITEM],
        "economy": [{"resource": "Wood", "source": "Trees", "use": "Walls"}],
        "win_condition": "Survive 10 nights.",
        "lose_condition": "Die.",
    },
    S.Narrative: {
        "story_premise": "The outbreak happened.",
        "tone": "Grim",
        "key_characters": [{"name": "Sam", "role": "Hero", "description": "A survivor."}],
        "enemies": [{"name": "Walker", "behavior": "Slow", "threat": "low"}],
        "locations": [ITEM, ITEM],
    },
    S.ArtAudio: {
        "art_style": "Pixel art.",
        "color_palette": ["Grey #555555", "Red #AA0000", "Black #000000"],
        "visual_references": ["Project Zomboid"],
        "ui_style": "Minimal",
        "music": "Dark ambient",
        "sound_effects": ["Groan", "Hammer", "Shot"],
    },
    S.Technical: {
        "engine_notes": "Use TileMaps.",
        "scenes": [{"name": "Main", "purpose": "Game"}, {"name": "Menu", "purpose": "Start"}],
        "core_systems": [ITEM, ITEM, ITEM],
        "mvp_scope": ["Move", "Build", "Survive"],
        "stretch_goals": [],
        "risks": [],
    },
    S.Review: {
        "score": 7,
        "summary": "Solid.",
        "strengths": ["Clear loop"],
        "issues": [{"section": "progression", "problem": "Wood unused.", "fix": "Spend wood on walls."}],
    },
}


@pytest.fixture
def fake_llm(monkeypatch):
    calls: list[type] = []

    async def complete_json(role, system, user, schema, check=None, **kwargs):
        calls.append(schema)
        value = schema.model_validate(CANNED[schema])
        assert check is None or check(value) is None
        return LLMResult(value, "fake", f"fake-{role}", 1, 100)

    monkeypatch.setattr(router, "complete_json", complete_json)
    monkeypatch.setattr(router, "is_configured", lambda: True)
    return calls


def test_generate_writes_gdd(client, fake_llm):
    project = client.post("/api/v1/projects", json=PAYLOAD).json()

    response = client.post(f"/api/v1/projects/{project['id']}/generate")
    assert response.status_code == 202
    assert response.json()["number"] == 1

    # TestClient runs background tasks before returning, so the run is finished here.
    run = client.get(f"/api/v1/projects/{project['id']}/runs/latest").json()
    assert run["status"] == "completed", run
    assert [t["status"] for t in run["tasks"]] == ["completed"] * 9
    concept_task = run["tasks"][0]
    assert concept_task["model"] == "fake-reasoning" and concept_task["tokens"] == 100

    gdd = client.get(f"/api/v1/projects/{project['id']}/gdd").json()
    assert gdd["version"] == 1
    assert gdd["content"]["title"] == "Last Light"
    assert set(gdd["content"]["sections"]) == {"gameplay", "progression", "narrative", "art_audio", "technical"}
    assert gdd["content"]["revised_sections"] == ["progression"]

    # concept + 5 sections + review + 1 revision
    assert len(fake_llm) == 8
    assert client.get(f"/api/v1/projects/{project['id']}").json()["status"] == "planned"


def test_regenerate_creates_new_version(client, fake_llm):
    project = client.post("/api/v1/projects", json=PAYLOAD).json()
    client.post(f"/api/v1/projects/{project['id']}/generate")
    second = client.post(f"/api/v1/projects/{project['id']}/generate")
    assert second.status_code == 202
    assert second.json()["number"] == 2
    assert client.get(f"/api/v1/projects/{project['id']}/gdd").json()["version"] == 2


def test_failed_agent_fails_run(client, monkeypatch):
    async def broken(*args, **kwargs):
        raise LLMError("all models rate limited")

    monkeypatch.setattr(router, "complete_json", broken)
    monkeypatch.setattr(router, "is_configured", lambda: True)

    project = client.post("/api/v1/projects", json=PAYLOAD).json()
    client.post(f"/api/v1/projects/{project['id']}/generate")

    run = client.get(f"/api/v1/projects/{project['id']}/runs/latest").json()
    assert run["status"] == "failed"
    assert "rate limited" in run["error"]
    assert run["tasks"][0]["status"] == "failed"
    assert all(t["status"] == "skipped" for t in run["tasks"][1:])
    assert client.get(f"/api/v1/projects/{project['id']}").json()["status"] == "failed"
    assert client.get(f"/api/v1/projects/{project['id']}/gdd").status_code == 404


def test_generate_without_keys_returns_503(client, monkeypatch):
    monkeypatch.setattr(router, "is_configured", lambda: False)
    project = client.post("/api/v1/projects", json=PAYLOAD).json()
    response = client.post(f"/api/v1/projects/{project['id']}/generate")
    assert response.status_code == 503


def test_no_run_yet_returns_404(client):
    project = client.post("/api/v1/projects", json=PAYLOAD).json()
    assert client.get(f"/api/v1/projects/{project['id']}/runs/latest").status_code == 404
