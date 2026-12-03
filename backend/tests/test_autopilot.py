"""Autopilot: every step starts by itself; a step that fails twice stops it with a reason."""

import pytest

from app.agents.art import stage_agents as SA
from app.agents.code import stage as STAGE
from app.services import autopilot_service as AP
from tests.test_change import world_llm  # noqa: F401  (fixture: answers the GDD, design and code agents)
from tests.test_code import world_content
from tests.test_generation import PAYLOAD


@pytest.fixture
def three_steps(monkeypatch, world_llm):  # noqa: F811
    """Autopilot over design document → world → code (the later steps need art agents and a release)."""
    monkeypatch.setattr(AP, "STEPS", AP.STEPS[:3])
    monkeypatch.setattr("app.agents.code.pipeline.GENERATED_DIR", __import__("pathlib").Path(__import__("tempfile").mkdtemp()))
    return world_llm


def test_autopilot_runs_every_step_by_itself(client, three_steps):
    created = client.post("/api/v1/projects", json=PAYLOAD).json()
    base = f"/api/v1/projects/{created['id']}"
    state = client.post(f"{base}/autopilot").json()
    # Background tasks run when the request ends: by now the chain has finished.
    state = client.get(f"{base}/autopilot").json()
    assert state["done"] == 3 and state["next"] is None and not state["autopilot"], state
    project = client.get(base).json()
    assert project["status"] == "completed" and project["autopilot_note"].startswith("Finished")
    runs = [client.get(f"{base}/gdd").status_code, client.get(f"{base}/world").status_code, client.get(f"{base}/code").status_code]
    assert runs == [200, 200, 200]


def test_autopilot_stops_after_a_step_fails_twice(client, three_steps, monkeypatch):
    created = client.post("/api/v1/projects", json=PAYLOAD).json()
    base = f"/api/v1/projects/{created['id']}"
    # Code generation fails every time (its runner raises).
    async def explode(*args, **kwargs):
        raise RuntimeError("the code agents are down")

    monkeypatch.setattr("app.agents.code.pipeline._generate_code", explode)
    client.post(f"{base}/autopilot")
    project = client.get(base).json()
    assert not project["autopilot"] and "game code failed twice" in project["autopilot_note"], project
    assert client.get(f"{base}/world").status_code == 200  # the steps before it are kept


def test_casting_checks_ids_and_models():
    world = world_content()
    check = SA.casting_check(world)
    ids = [c["id"] for c in SA.characters(world)]
    good = SA.Casting(picks=[SA.CastPick(character_id=i, model="Zombie_Male" if i != "player" else "Soldier_Male", reason="x") for i in ids])
    assert check(good) is None
    bad = SA.Casting(picks=[SA.CastPick(character_id=i, model="Robot_9000", reason="x") for i in ids])
    assert "unknown models" in check(bad)
    stage = SA.split_roles(world, SA.stage_dict(good, None))
    assert stage["cast"]["player"]["model"] == "Soldier_Male"
    assert set(stage["cast"]["enemies"]) == {e["id"] for e in world["characters"]["enemies"]}
    assert set(stage["cast"]["npcs"]) == {n["id"] for n in world["characters"]["npcs"]}


@pytest.mark.skipif(not (STAGE.ASSET_ROOT / STAGE.CHARACTERS).exists(), reason="3D asset library not installed")
def test_agent_picks_override_the_rules(monkeypatch):
    world = world_content()
    art = {"plan": {"props": [{"id": "car", "name": "Car", "zone_type": "street", "size": 2.0, "description": "x"}]},
           "stage": {"cast": {"player": {"model": "Knight_Male"}, "enemies": {"walker": {"model": "Goblin_Male"}}, "npcs": {}},
                     "props": {"prop_car": {"model": "cars/police", "glow": False}}}}
    data = STAGE.stage_data(world, art)
    assert data["cast"]["player"]["model"] == "Knight_Male"
    assert data["cast"]["enemies"]["walker"]["model"] == "Goblin_Male"
    assert data["cast"]["enemies"]["brute"]["model"].startswith("Zombie_")  # not picked: the rules fill in
    assert data["props"]["prop_car"]["model"] == "cars/police"


def _direction(world, clip="Walk", size=1.0):
    return SA.Direction3D(
        camera=SA.CameraStyle(pitch=35, distance=8, fov=40, lead=1.0, follow=6),
        moves=[SA.Moves(character_id=c["id"], idle="Idle", walk=clip, attack="Punch", shoot="Shoot_OneHanded",
                        hit="RecieveHit", die="Defeat", walk_speed=0.7, action_speed=1.0, size=size)
               for c in SA.characters(world)],
    )


def test_animation_director_checks_ids_and_clips():
    world = world_content()
    check = SA.direction_check(world)
    assert check(_direction(world)) is None
    assert "unknown clips" in check(_direction(world, clip="Moonwalk"))
    stage = SA.apply_direction({}, _direction(world, size=2.0))
    assert stage["camera"]["pitch"] == 35 and stage["moves"]["walker"]["size"] == 2.0


@pytest.mark.skipif(not (STAGE.ASSET_ROOT / STAGE.CHARACTERS).exists(), reason="3D asset library not installed")
def test_camera_and_moves_reach_the_game():
    world = world_content()
    art = {"plan": {"props": []}, "stage": SA.apply_direction({"cast": {}, "props": {}}, _direction(world))}
    data = STAGE.stage_data(world, art)
    assert data["camera"]["distance"] == 8 and data["moves"]["player"]["walk_speed"] == 0.7
    # Games made before the Animation Director keep the default camera (the stage fills it in).
    assert STAGE.stage_data(world, {"plan": {"props": []}})["camera"] == {}
