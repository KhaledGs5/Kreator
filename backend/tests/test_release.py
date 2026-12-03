"""Testing and build workflow tests (fake LLM + fake engine), plus the real play-test bot."""

import re
import zipfile

import pytest

from app.agents.build.pipeline import StorePage
from app.agents.code import agents as CA
from app.agents.code import godot, project
from app.agents.testing import agents as TA
from app.llm.router import LLMResult, router
from tests.test_code import ENEMY_CODE, PLAYER_CODE, RULES_CODE, gdd_content, world_content
from tests.test_design import DESIGN_CANNED, LEVEL_IDS, level_spec
from tests.test_generation import CANNED as GDD_CANNED
from tests.test_generation import PAYLOAD


def bot_report(level: str, passed: bool) -> dict:
    return {
        "level": level,
        "outcome": "exited" if passed else "timeout",
        "seconds": 40.0 if passed else 180.0,
        "deaths": 0 if passed else 3,
        "min_health_pct": 50.0,
        "objectives_incomplete": [] if passed else ["Reach the safe house"],
    }


TEST_REPORT = {
    "verdict": "needs_work",
    "score": 5,
    "summary": "The brute is too strong.",
    "strengths": ["Clear levels"],
    "issues": [
        {"severity": "major", "level": "harbor", "problem": "3 deaths", "evidence": "deaths 3", "fix": "lower damage", "targets": ["enemy_brute"]},
        {"severity": "minor", "level": "all", "problem": "slow", "evidence": "40 s", "fix": "faster", "targets": ["player"]},
        {"severity": "major", "level": "all", "problem": "art", "evidence": "-", "fix": "-", "targets": ["design"]},
    ],
}

STORE_PAGE = {
    "title": "Last Light",
    "tagline": "Survive the night.",
    "short_description": "A short 2D survival prototype.",
    "description": "Scavenge.\n\nSurvive.",
    "features": ["3 levels", "2 enemies", "Barricades"],
    "how_to_play": ["Move with WASD", "Click to swing", "Build with B"],
}


@pytest.fixture
def release_llm(monkeypatch):
    calls: list[str] = []
    canned = {**GDD_CANNED, **DESIGN_CANNED}

    async def complete_json(role, system, user, schema, check=None, **kwargs):
        if schema is CA.ScriptFile:
            target = re.search(r"YOUR TASK\nWrite (game/[\w/]+\.gd)", user).group(1)
            calls.append(target)
            code = PLAYER_CODE if target == project.PLAYER_PATH else RULES_CODE if target == project.RULES_PATH else ENEMY_CODE
            if "Play-test finding" in user:
                code = code.replace("max_health = 30.0", "max_health = 20.0")
            value = CA.ScriptFile(code=code, notes="ok")
        elif schema is TA.TestReport:
            calls.append("analysis")
            value = TA.TestReport.model_validate(TEST_REPORT)
        elif schema is StorePage:
            calls.append("store")
            value = StorePage.model_validate(STORE_PAGE)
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
    plays: list[dict] = []
    runtime = tmp_path / "Godot_fake.exe"
    runtime.write_bytes(b"not really godot")

    def playtest(files):
        plays.append(files)
        passed = len(plays) > 1  # the balanced game does better
        return godot.PlaytestResult(
            ran=True, finished=True, levels=[bot_report(level, passed or i < 2) for i, level in enumerate(LEVEL_IDS)]
        )

    monkeypatch.setattr(godot, "playtest", playtest)
    monkeypatch.setattr(godot, "smoke_test", lambda files, n: godot.SmokeResult(ran=True, passed=True, levels_ok=LEVEL_IDS))
    monkeypatch.setattr(godot, "engine_version", lambda: "4.7.2")
    monkeypatch.setattr(godot, "find_godot", lambda: runtime)
    monkeypatch.setattr(godot, "find_godot_gui", lambda: runtime)
    monkeypatch.setattr("app.services.generation_service.find_godot", lambda: runtime)
    monkeypatch.setattr("app.agents.code.pipeline.GENERATED_DIR", tmp_path / "generated")
    return plays


def _coded_project(client) -> str:
    created = client.post("/api/v1/projects", json=PAYLOAD).json()
    base = f"/api/v1/projects/{created['id']}"
    for step in ("generate", "design", "code"):
        assert client.post(f"{base}/{step}").status_code == 202
        assert client.get(f"{base}/runs/latest").json()["status"] == "completed"
    return base


def test_testing_requires_code(client, release_llm, fake_engine):
    created = client.post("/api/v1/projects", json=PAYLOAD).json()
    assert client.post(f"/api/v1/projects/{created['id']}/test").status_code == 409


def test_testing_analyses_fixes_and_retests(client, release_llm, fake_engine):
    base = _coded_project(client)
    code_version = client.get(f"{base}/code").json()["version"]
    release_llm.clear()

    assert client.post(f"{base}/test").status_code == 202
    run = client.get(f"{base}/runs/latest").json()
    assert run["status"] == "completed", run
    assert [t["key"] for t in run["tasks"]] == [
        "playtest", "analysis", "balance", "retest", "analysis_2", "balance_2", "retest_2", "report"
    ]
    # Round 1 fixed every level, so round 2 is skipped.
    assert [t["status"] for t in run["tasks"][4:7]] == ["skipped"] * 3

    # Only the major issue in a code file is fixed; minor and design issues are reported, not applied.
    assert release_llm == ["analysis", "game/enemies/brute.gd"]
    assert len(fake_engine) == 2

    report = client.get(f"{base}/test").json()["content"]
    assert report["before"]["levels_passed"] == 2 and report["after"]["levels_passed"] == 3
    assert report["revised"] == ["enemy_brute"] and len(report["rounds"]) == 1
    assert report["level_names"]["downtown"] == "Downtown"

    code = client.get(f"{base}/code").json()
    assert code["version"] == code_version + 1
    assert "max_health = 20.0" in code["content"]["files"]["game/enemies/brute.gd"]
    assert "max_health = 30.0" in code["content"]["files"]["game/enemies/walker.gd"]
    assert client.get(base).json()["status"] == "tested"


def test_build_packages_portable_windows_build(client, release_llm, fake_engine):
    base = _coded_project(client)
    assert client.post(f"{base}/build").status_code == 202
    run = client.get(f"{base}/runs/latest").json()
    assert run["status"] == "completed", run

    build = client.get(f"{base}/build").json()["content"]
    assert build["store_page"]["title"] == "Last Light" and build["verified"] is True

    download = client.get(f"{base}/build/download")
    assert download.status_code == 200
    names = zipfile.ZipFile(__import__("io").BytesIO(download.content)).namelist()
    root = names[0].split("/")[0]
    assert f"{root}/Play.bat" in names and f"{root}/engine/godot.exe" in names
    assert f"{root}/game/project.godot" in names and f"{root}/README.txt" in names
    assert client.get(base).json()["status"] == "completed"


def test_testing_undoes_changes_that_make_the_game_worse(client, release_llm, fake_engine, monkeypatch):
    base = _coded_project(client)
    code_before = client.get(f"{base}/code").json()
    plays: list[int] = []

    def playtest(files):
        plays.append(1)
        passing = 2 if len(plays) == 1 else 1  # every balance attempt makes things worse
        return godot.PlaytestResult(
            ran=True, finished=True, levels=[bot_report(level, i < passing) for i, level in enumerate(LEVEL_IDS)]
        )

    monkeypatch.setattr(godot, "playtest", playtest)
    assert client.post(f"{base}/test").status_code == 202
    assert client.get(f"{base}/runs/latest").json()["status"] == "completed"

    report = client.get(f"{base}/test").json()["content"]
    assert [r["undone_as_worse"] for r in report["rounds"]] == [True, True]
    assert report["revised"] == []
    assert report["after"]["levels_passed"] == report["before"]["levels_passed"] == 2
    code_after = client.get(f"{base}/code").json()
    assert code_after["version"] == code_before["version"]
    assert code_after["content"]["files"]["game/enemies/brute.gd"] == code_before["content"]["files"]["game/enemies/brute.gd"]


@pytest.mark.skipif(godot.find_godot() is None, reason="Godot not installed")
def test_real_bot_plays_every_level():
    world = world_content()
    # The walker waits on the way to the exit, so the bot has to fight past it (the building's walls send
    # the bot out through its doorway, which no longer passes the walker's original spot).
    for level in world["world"]["levels"]:
        for placement in level["layout"]["placements"]:
            if placement["kind"] == "enemy_spawn":
                placement["x"], placement["y"] = 27, 10
    scripts = {project.PLAYER_PATH: PLAYER_CODE, project.RULES_PATH: RULES_CODE}
    for enemy in world["characters"]["enemies"]:
        scripts[project.enemy_path(enemy["id"])] = ENEMY_CODE
    result = godot.playtest(project.assemble(gdd_content(), world, scripts, godot.engine_version()))
    assert result.finished, result.log_tail
    assert [r["level"] for r in result.levels] == LEVEL_IDS
    assert not result.errors, [e.render() for e in result.errors]
    assert result.levels[0]["items_collected"] >= 1
    assert any(level["abilities_used"] for level in result.levels)  # the bot fought somewhere
    # Seeded and fixed-fps: the same game always plays out the same way.
    again = godot.playtest(project.assemble(gdd_content(), world, scripts, godot.engine_version()))
    assert again.levels == result.levels
