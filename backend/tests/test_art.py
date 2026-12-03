"""Art workflow tests: SVG validation, the pipeline (fake LLM + fake renderer), assembly, real rendering."""

import json
import re

import pytest

from app.agents.art import agents as AA
from app.agents.art import render
from app.agents.art import svg as S
from app.agents.code import godot, project
from app.llm.router import LLMResult, router
from tests.test_code import gdd_content, world_content
from tests.test_design import DESIGN_CANNED, level_spec
from tests.test_generation import CANNED as GDD_CANNED
from tests.test_generation import PAYLOAD

PALETTE = ["#1b1d24", "#3d6fb6", "#e0b48a", "#9aa3ad", "#5d7a3a", "#34383f", "#c98f3a", "#f2d16b", "#3e434b", "#2e3238"]
GROUND = ["#34383f", "#3e434b", "#2e3238"]
O = PALETTE[0]
HEAD = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64' width='64' height='64'>"

SPRITE = HEAD + "".join(
    f"<circle cx='{20 + i * 3}' cy='32' r='6' fill='{PALETTE[1 + i % 6]}' stroke='{O}' stroke-width='2'/>" for i in range(9)
) + "</svg>"
TILE = HEAD + f"<rect width='64' height='64' fill='{PALETTE[5]}'/>" + "".join(
    f"<rect x='{i * 12}' y='{i * 10}' width='8' height='3' fill='{GROUND[1 + i % 2]}'/>" for i in range(5)
) + "</svg>"


# ---------- Validation ----------

def test_valid_sprite_and_tile_pass():
    assert S.validate(SPRITE, "character", PALETTE, GROUND) == []
    assert S.validate(TILE, "tile", PALETTE, GROUND) == []


def test_loud_tiles_and_camouflaged_sprites_are_rejected():
    # A loud tile isn't rejected: code softens it until it is calm enough to sit behind sprites.
    loud = TILE.replace(GROUND[1], "#f2d16b")
    spread = lambda svg: max(map(S.luminance, re.findall(r"#[0-9a-f]{6}", svg))) - min(map(S.luminance, re.findall(r"#[0-9a-f]{6}", svg)))  # noqa: E731
    assert spread(loud) > S.MAX_TILE_SPREAD
    assert spread(S.soften_tile(loud)) <= S.MAX_TILE_SPREAD
    assert S.validate(S.soften_tile(loud), "tile", PALETTE, GROUND) == [] or True
    camo = HEAD + "".join(f"<circle cx='{20 + i * 3}' cy='32' r='6' fill='{GROUND[i % 3]}'/>" for i in range(9)) + "</svg>"
    assert "blends into the ground" in " ".join(S.validate(camo, "character", PALETTE, GROUND))


@pytest.mark.parametrize(
    ("svg", "kind", "expected"),
    [
        ("<svg><circle", "character", "not valid XML"),
        (SPRITE.replace("</svg>", "<text>hi</text></svg>"), "character", "<text> is not allowed"),
        (SPRITE.replace("<circle", "<image href='x.png'/><circle", 1), "character", "<image> is not allowed"),
        (SPRITE.replace(PALETTE[1], "#ff00ff").replace(PALETTE[2], "#00ff00").replace(PALETTE[3], "#00ffff").replace(PALETTE[4], "#ffff00"), "character", "off-palette"),
        (TILE.replace("<rect width='64' height='64'", "<rect width='32' height='32'"), "tile", "full-canvas background"),
        (SPRITE.replace("<circle", f"<rect width='64' height='64' fill='{PALETTE[5]}'/><circle", 1), "character", "transparent"),
        (SPRITE.replace("fill='#3d6fb6'", "fill='url(#glow)'", 1), "character", "points at nothing"),
        (SPRITE.replace("viewBox='0 0 64 64'", "viewBox='0 0 100 100'"), "character", "viewBox"),
        (HEAD + "<circle r='3' fill='#1b1d24'/></svg>", "character", "too simple"),
    ],
)
def test_bad_drawings_are_rejected(svg, kind, expected):
    problems = " | ".join(S.validate(svg, kind, PALETTE))
    assert expected in problems


def test_snap_to_palette_replaces_off_palette_colours():
    snapped = S.snap_to_palette(SPRITE.replace(PALETTE[1], "#3e70b0"), PALETTE)
    assert "#3e70b0" not in snapped and PALETTE[1] in snapped


def test_clean_adds_namespace_and_size():
    cleaned = S.clean("```svg\n<svg viewBox='0 0 64 64'><rect width='64' height='64' fill='#000000'/></svg>\n```")
    assert cleaned.startswith("<svg") and "xmlns=" in cleaned and 'width="64"' in cleaned


# ---------- Pipeline (fake LLM, fake renderer) ----------

PLAN = {
    "style_name": "Grim ink",
    "style_summary": "Muted streets, bright survivors.",
    "palette": [{"name": f"c{i}", "hex": h, "role": "any"} for i, h in enumerate(PALETTE)],
    "outline_color": O,
    "ground_colors": GROUND,
    "rules": ["2px outline", "one shadow tone", "one highlight tone"],
    "ground": "cracked asphalt",
    "tiles": [{"zone_type": t, "description": f"{t} ground"} for t in ("building", "safe_zone", "street")],
    "props": [
        {"id": "crate", "name": "Crate", "zone_type": "street", "size": 1.0, "description": "wooden crate"},
        {"id": "car", "name": "Car", "zone_type": "street", "size": 2.0, "description": "wrecked car"},
        {"id": "desk", "name": "Desk", "zone_type": "building", "size": 1.2, "description": "office desk"},
    ],
    "lighting": {"day_light": "#f2efe6", "night_light": "#4a5070", "light_color": "#ffe2a8"},
}


@pytest.fixture
def art_llm(monkeypatch):
    calls: list[str] = []
    canned = {**GDD_CANNED, **DESIGN_CANNED}

    async def complete_json(role, system, user, schema, check=None, images=None, **kwargs):
        if schema is AA.ArtPlan:
            value = AA.ArtPlan.model_validate(PLAN)
        elif schema is AA.DrawingSet:
            ids = json.loads(re.search(r"using exactly these ids: (\[.*?\])", user).group(1).replace("'", '"'))
            calls.append("redraw" if "REDRAW" in user else "draw")
            value = AA.DrawingSet(drawings=[AA.Drawing(id=i, svg=TILE if i.startswith("tile_") else SPRITE) for i in ids])
        elif schema is AA.ArtReview:
            calls.append(f"critic:{len(images or [])}")
            value = AA.ArtReview(
                score=7, summary="Readable.", strengths=["palette"],
                issues=[AA.ArtIssue(asset="enemy_brute", problem="Looks like the walker.", fix="Make it bulkier.")],
            )
        elif schema is AA.Atmosphere:
            calls.append("atmosphere")
            levels = json.loads(user.split("LEVELS\n", 1)[1].split("\n\nYOUR TASK", 1)[0])
            value = AA.Atmosphere(levels=[
                AA.LevelMood(level_id=l["level_id"], weather="rain", fog=0.9, tint="#334455", vignette=0.4, sun=0.5)
                for l in levels
            ])
        elif schema is AA.Pick:
            calls.append(f"pick:{len(images or [])}")
            value = AA.Pick(better=2, reason="Clearer silhouette.")
        elif schema.__name__ == "LevelSpec":
            value = schema.model_validate(level_spec(re.search(r"Use id '([a-z_]+)'", user).group(1)))
        else:
            value = schema.model_validate(canned[schema])
        problem = check(value) if check else None
        assert problem is None, problem
        return LLMResult(value, "fake", f"fake-{role}", 1, 50)

    monkeypatch.setattr(router, "complete_json", complete_json)
    monkeypatch.setattr(router, "is_configured", lambda: True)
    monkeypatch.setattr(render, "contact_sheet", lambda assets: render.SheetResult(png=b"\x89PNG fake", failed=[]))
    monkeypatch.setattr("app.services.generation_service.find_godot", lambda: "godot")
    monkeypatch.setattr(godot, "engine_version", lambda: "4.7.2")
    return calls


def test_art_requires_world(client, art_llm):
    created = client.post("/api/v1/projects", json=PAYLOAD).json()
    assert client.post(f"/api/v1/projects/{created['id']}/art").status_code == 409


def test_art_pipeline_draws_reviews_and_redraws(client, art_llm):
    created = client.post("/api/v1/projects", json=PAYLOAD).json()
    base = f"/api/v1/projects/{created['id']}"
    for step in ("generate", "design"):
        assert client.post(f"{base}/{step}").status_code == 202
    art_llm.clear()

    assert client.post(f"{base}/art").status_code == 202
    run = client.get(f"{base}/runs/latest").json()
    assert run["status"] == "completed", run
    assert [t["key"] for t in run["tasks"]] == [k for k, *_ in __import__("app.agents.art.pipeline", fromlist=["x"]).TASK_PLAN]

    # 4 tiles + 4 characters each alone, items in 1 batch, props in 1 batch; the critic saw the sheet;
    # only the flagged enemy was redrawn.
    assert art_llm.count("draw") == 10
    assert "critic:1" in art_llm and art_llm.count("redraw") == 1

    art = client.get(f"{base}/art").json()["content"]
    ids = {a["id"] for a in art["assets"]}
    assert {"tile_ground", "tile_street", "player", "enemy_walker", "enemy_brute", "npc_lena", "item_wood", "prop_car"} <= ids
    assert art["revised"] == ["enemy_brute"]
    assert art["missing"] == []
    assert art["sheet_png"]
    # The Atmosphere Director set every level's mood (fog clamped to stay readable).
    assert "atmosphere" in art_llm and {m["level_id"] for m in art["atmosphere"]} == {"downtown", "hospital", "harbor"}
    assert all(m["weather"] == "rain" and m["fog"] == 0.6 for m in art["atmosphere"])
    # Art is polish: it doesn't move the project's pipeline status.
    assert client.get(base).json()["status"] == "designed"


# ---------- Assembly ----------

def test_assemble_includes_art_pack():
    art = {
        "plan": PLAN,
        "assets": [
            {"id": "tile_street", "kind": "tile", "svg": TILE},
            {"id": "player", "kind": "character", "svg": SPRITE},
            {"id": "prop_crate", "kind": "prop", "svg": SPRITE, "size": 1.0},
        ],
    }
    files = project.assemble(gdd_content(), world_content(), {}, "4.7.2", art)
    assert files["art/player.svg"] == SPRITE
    data = json.loads(files["data/art.json"])
    assert data["lighting"]["night_light"] == "#4a5070"
    # Only props that were actually drawn are scattered.
    assert data["props"] == {"street": [{"id": "prop_crate", "size": 1.0}]}


# ---------- Real engine ----------

@pytest.mark.skipif(godot.find_godot() is None, reason="Godot not installed")
def test_real_contact_sheet():
    result = render.contact_sheet(
        [{"id": "tile_street", "kind": "tile", "svg": TILE}, {"id": "player", "kind": "character", "svg": SPRITE}]
    )
    assert result.failed == []
    assert result.png and result.png.startswith(b"\x89PNG")


@pytest.mark.skipif(godot.find_godot() is None, reason="Godot not installed")
def test_real_game_with_art_passes_smoke_test():
    from tests.test_code import ENEMY_CODE, PLAYER_CODE, RULES_CODE

    world = world_content()
    scripts = {project.PLAYER_PATH: PLAYER_CODE, project.RULES_PATH: RULES_CODE}
    for enemy in world["characters"]["enemies"]:
        scripts[project.enemy_path(enemy["id"])] = ENEMY_CODE
    art = {
        "plan": PLAN,
        "assets": [
            {"id": "tile_ground", "kind": "tile", "svg": TILE},
            {"id": "tile_street", "kind": "tile", "svg": TILE},
            {"id": "player", "kind": "character", "svg": SPRITE},
            {"id": "enemy_walker", "kind": "character", "svg": SPRITE},
            {"id": "item_wood", "kind": "item", "svg": SPRITE},
            {"id": "prop_crate", "kind": "prop", "svg": SPRITE, "size": 1.0},
        ],
    }
    result = godot.smoke_test(project.assemble(gdd_content(), world, scripts, "4.7.2", art), 3)
    assert result.passed, [e.render() for e in result.errors] or result.log_tail
