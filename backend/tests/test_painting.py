"""Painted art: image clean-up, the painting pipeline (fake image model) and Godot loading painted art."""

import base64
import io
import json
import re

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.agents.art import agents as AA
from app.agents.art import imaging, render
from app.agents.code import godot, project
from app.core.config import settings
from app.llm import painter as P
from app.llm.router import router
from tests.test_art import PLAN, SPRITE, TILE, art_llm  # noqa: F401  (fixture)
from tests.test_code import gdd_content, world_content
from tests.test_generation import PAYLOAD


def painted_figure(width: int = 300, height: int = 700) -> bytes:
    """A fake painting: a figure on a white background, like the image model returns."""
    image = Image.new("RGB", (1024, 1024), "white")
    draw = ImageDraw.Draw(image)
    left, top = (1024 - width) // 2, 150
    draw.ellipse((left + width * 0.3, top, left + width * 0.7, top + height * 0.25), fill=(200, 160, 130))
    draw.rectangle((left, top + height * 0.25, left + width, top + height), fill=(40, 70, 140))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG")
    return buffer.getvalue()


def painted_texture() -> bytes:
    # Blotchy ground: large features, so its edges don't match when repeated as-is.
    rng = np.random.default_rng(1)
    coarse = Image.fromarray((rng.random((12, 12, 3)) * 120 + 40).astype(np.uint8))
    buffer = io.BytesIO()
    coarse.resize((1024, 1024), Image.BICUBIC).save(buffer, "JPEG")
    return buffer.getvalue()


def white_key(image: Image.Image) -> Image.Image:
    """Stands in for the segmentation model: near-white becomes transparent."""
    rgba = image.convert("RGBA")
    arr = np.asarray(rgba).copy()
    arr[..., 3] = np.where(arr[..., :3].min(axis=2) > 235, 0, 255)
    return Image.fromarray(arr)


@pytest.fixture(autouse=True)
def fast_cutout(monkeypatch):
    monkeypatch.setattr(imaging, "_remove_background", white_key)


# ---------- Clean-up ----------


def test_sprite_stands_on_the_canvas_like_svg_art():
    image = imaging.decode(imaging.sprite(painted_figure(), "character"))
    assert image.size == (192, 192) and image.mode == "RGBA"
    alpha = np.asarray(image.getchannel("A")) > 0
    rows = np.where(alpha.any(axis=1))[0]
    # Feet at 92% of the height, head near the top; background transparent.
    assert abs(rows.max() - 0.92 * 192) <= 2 and rows.min() < 0.2 * 192
    assert not alpha[0, 0] and not alpha[-1, -1]


def test_items_are_centred():
    image = imaging.decode(imaging.sprite(painted_figure(400, 400), "item"))
    assert image.size == (96, 96)
    alpha = np.asarray(image.getchannel("A")) > 0
    rows, cols = np.where(alpha.any(axis=1))[0], np.where(alpha.any(axis=0))[0]
    assert abs((rows.min() + rows.max()) / 2 - 48) <= 2 and abs((cols.min() + cols.max()) / 2 - 48) <= 2


def test_unusable_paintings_are_rejected_with_a_reason():
    blank = io.BytesIO()
    Image.new("RGB", (1024, 1024), "white").save(blank, "JPEG")
    with pytest.raises(imaging.AssetRejected, match="nothing was left"):
        imaging.sprite(blank.getvalue(), "character")
    with pytest.raises(imaging.AssetRejected, match="whole frame"):
        imaging.sprite(painted_texture(), "prop")


def test_tiles_repeat_without_seams():
    image = np.asarray(imaging.decode(imaging.tile(painted_texture())).convert("RGB"), dtype=float)
    assert image.shape == (imaging.TILE_PX, imaging.TILE_PX, 3)
    raw = np.asarray(Image.open(io.BytesIO(painted_texture())).convert("RGB").resize(image.shape[:2]), dtype=float)
    for axis in (0, 1):
        inside = np.abs(np.diff(image, axis=axis)).mean()  # neighbouring pixels inside the tile
        across = np.abs(np.take(image, 0, axis=axis) - np.take(image, -1, axis=axis)).mean()  # meet when repeated
        before = np.abs(np.take(raw, 0, axis=axis) - np.take(raw, -1, axis=axis)).mean()
        assert across <= inside * 2 and across < before / 5, (axis, across, inside, before)


# ---------- Pipeline ----------


@pytest.fixture
def paint(monkeypatch, art_llm):  # noqa: F811
    """Painting on, with a fake image model; paint prompts answered by a fake writer."""
    state = {"left": 1000, "prompts": [], "blocked": 0}
    monkeypatch.setattr(settings, "art_mode", "paint")
    monkeypatch.setattr(P.painter, "configured", lambda: True)
    monkeypatch.setattr(P.painter, "_exhausted_until", 0.0)

    async def fake_paint(prompt: str) -> bytes:
        if state["left"] <= 0:
            P.painter._exhausted_until = 1e18
            raise P.PainterUnavailable("used up")
        if "blood" in prompt:
            state["blocked"] += 1
            raise P.PromptBlocked("nsfw")
        state["left"] -= 1
        state["prompts"].append(prompt)
        return painted_texture() if "seamless ground texture" in prompt else painted_figure()

    monkeypatch.setattr(P.painter, "paint", fake_paint)
    drawing_llm = router.complete_json

    async def complete_json(role, system, user, schema, check=None, images=None, **kwargs):
        if schema is AA.PaintPrompts:
            art_llm.append("repaint" if "REPAINT" in user else "write")
            ids = json.loads(re.search(r"Use exactly these ids: (\[.*?\])", user).group(1).replace("'", '"'))
            value = AA.PaintPrompts(prompts=[
                AA.PaintPrompt(id=i, prompt=f"A detailed {i.replace('_', ' ')} with worn materials" + (", blood on the jacket." if i == "player" else "."))
                for i in ids
            ])
            assert check(value) is None
            from app.llm.router import LLMResult

            return LLMResult(value, "fake", "fake-writer", 1, 20)
        if schema is AA.SafePrompt:
            from app.llm.router import LLMResult

            art_llm.append("safe")
            return LLMResult(AA.SafePrompt(prompt="A survivor in a red-stained, worn denim jacket."), "fake", "fake-writer", 1, 20)
        return await drawing_llm(role, system, user, schema, check=check, images=images, **kwargs)

    monkeypatch.setattr(router, "complete_json", complete_json)
    return state


def _designed_project(client) -> str:
    created = client.post("/api/v1/projects", json=PAYLOAD).json()
    base = f"/api/v1/projects/{created['id']}"
    for step in ("generate", "design"):
        assert client.post(f"{base}/{step}").status_code == 202
    return base


def test_art_pipeline_paints_every_asset(client, paint, art_llm):  # noqa: F811
    base = _designed_project(client)
    art_llm.clear()
    assert client.post(f"{base}/art").status_code == 202
    run = client.get(f"{base}/runs/latest").json()
    assert run["status"] == "completed", run

    art = client.get(f"{base}/art").json()["content"]
    assert art["assets"] and all("webp" in a and "svg" not in a for a in art["assets"]), [a["id"] for a in art["assets"] if "webp" not in a]
    assert "draw" not in art_llm  # no SVG artists needed
    # The critic flagged enemy_brute: its prompt was rewritten with the notes and it was painted again.
    assert "repaint" in art_llm and art["revised"] == ["enemy_brute"]
    # Every prompt carries the kind's framing and the style.
    assert all("Style: Grim ink" in p for p in paint["prompts"])
    assert any("plain white background" in p for p in paint["prompts"])
    assert any("seamless ground texture" in p for p in paint["prompts"])
    tasks = {t["key"]: t for t in run["tasks"]}
    assert "FLUX.1 schnell" in tasks["character"]["model"]
    # Every painted image has a normal map for the game's lights.
    assert all(a.get("normal") for a in art["assets"])
    # Characters were painted twice; the critic saw both options side by side and kept its pick.
    characters = [a for a in art["assets"] if a["kind"] == "character"]
    assert characters and all(a["picked"].startswith("option 2 of 2") for a in characters)
    assert "pick:1" in art_llm


def test_when_free_images_run_out_the_rest_is_drawn(client, paint, art_llm, monkeypatch):  # noqa: F811
    base = _designed_project(client)
    paint["left"] = 5
    monkeypatch.setattr(settings, "art_candidates", 1)  # one image per asset, so exactly 5 get painted
    assert client.post(f"{base}/art").status_code == 202
    assert client.get(f"{base}/runs/latest").json()["status"] == "completed"
    art = client.get(f"{base}/art").json()["content"]
    painted = [a["id"] for a in art["assets"] if "webp" in a]
    drawn = [a["id"] for a in art["assets"] if "svg" in a]
    assert len(painted) == 5 and drawn and art["missing"] == []


# ---------- Game files ----------


def _painted_art() -> dict:
    sprite = imaging.sprite(painted_figure(), "character")
    return {
        "plan": PLAN,
        "assets": [
            {"id": "tile_ground", "kind": "tile", "webp": imaging.tile(painted_texture())},
            {"id": "tile_street", "kind": "tile", "svg": TILE},
            {"id": "player", "kind": "character", "webp": sprite},
            {"id": "enemy_walker", "kind": "character", "webp": sprite},
            {"id": "item_wood", "kind": "item", "webp": imaging.sprite(painted_figure(400, 400), "item")},
            {"id": "prop_crate", "kind": "prop", "webp": sprite, "size": 1.0},
        ],
    }


def test_assemble_writes_painted_art_as_text():
    art = _painted_art()
    art["atmosphere"] = [{"level_id": "downtown", "weather": "rain", "fog": 0.3, "tint": "#334455", "vignette": 0.5, "sun": 0.4}]
    files = project.assemble(gdd_content(), world_content(), {}, "4.7.2", art)
    assert base64.b64decode(files["art/player.webp.b64"])[:4] == b"RIFF"
    # Normal maps travel with painted art (made on the fly for packs that don't have them yet).
    assert base64.b64decode(files["art/player.normal.webp.b64"])[:4] == b"RIFF"
    assert "art/tile_street.normal.webp.b64" not in files  # drawn art has none
    assert json.loads(files["data/art.json"])["atmosphere"]["downtown"]["weather"] == "rain"
    assert "art/player.svg" not in files and files["art/tile_street.svg"] == TILE
    data = json.loads(files["data/art.json"])
    assert data["tile_spans"] == {"tile_ground": project.PAINTED_TILE_SPAN}
    assert "default_texture_filter=3" in files["project.godot"]


@pytest.mark.skipif(godot.find_godot() is None, reason="Godot not installed")
def test_real_contact_sheet_with_painted_art():
    assets = [{k: a[k] for k in ("id", "kind", "svg", "webp") if k in a} for a in _painted_art()["assets"]]
    result = render.contact_sheet(assets)
    assert result.failed == [], result.log_tail
    assert result.png and result.png.startswith(b"\x89PNG")


@pytest.mark.skipif(godot.find_godot() is None, reason="Godot not installed")
def test_real_game_with_painted_art_passes_smoke_test():
    from tests.test_code import ENEMY_CODE, PLAYER_CODE, RULES_CODE

    world = world_content()
    scripts = {project.PLAYER_PATH: PLAYER_CODE, project.RULES_PATH: RULES_CODE}
    for enemy in world["characters"]["enemies"]:
        scripts[project.enemy_path(enemy["id"])] = ENEMY_CODE
    result = godot.smoke_test(project.assemble(gdd_content(), world, scripts, "4.7.2", _painted_art()), 3)
    assert result.passed, [e.render() for e in result.errors] or result.log_tail


def test_prompts_the_safety_filter_refuses_are_reworded(client, paint, art_llm):  # noqa: F811
    base = _designed_project(client)
    assert client.post(f"{base}/art").status_code == 202
    art = client.get(f"{base}/art").json()["content"]
    player = next(a for a in art["assets"] if a["id"] == "player")
    # Refused once ("blood"), reworded by a writer, then painted.
    assert paint["blocked"] >= 1 and "safe" in art_llm
    assert "webp" in player and "denim jacket" in player["prompt"]


def test_normal_maps_face_the_viewer_on_flat_areas():
    flat = imaging.decode(imaging.normal_map(imaging.tile(painted_texture()), tile=True)).convert("RGB")
    rgb = np.asarray(flat, dtype=float).mean(axis=(0, 1))
    assert abs(rgb[0] - 128) < 12 and abs(rgb[1] - 128) < 12 and rgb[2] > 230


def test_repaint_one_asset_from_the_art_tab(client, paint, art_llm):  # noqa: F811
    base = _designed_project(client)
    assert client.post(f"{base}/art").status_code == 202
    before = client.get(f"{base}/art").json()
    paint["prompts"].clear()
    art_llm.clear()

    change = client.post(f"{base}/art/item_wood/repaint", json={"note": "Make it a bundle of planks"}).json()
    assert change["request"].startswith("Repaint")
    change = next(c for c in client.get(f"{base}/changes").json() if c["id"] == change["id"])
    assert change["status"] == "applied", change
    assert "router" not in art_llm  # ready-planned: no Change Router call
    after = client.get(f"{base}/art").json()
    assert after["version"] == before["version"] + 1
    # The note reached the painter as repaint notes; an item is painted once.
    assert "repaint" in art_llm and len(paint["prompts"]) == 1
    assert client.post(f"{base}/art/nope/repaint", json={}).status_code == 409


def test_repaint_is_refused_while_free_images_are_used_up(client, paint, art_llm):  # noqa: F811
    base = _designed_project(client)
    assert client.post(f"{base}/art").status_code == 202
    P.painter._exhausted_until = 1e18
    response = client.post(f"{base}/art/player/repaint", json={})
    assert response.status_code == 409 and "used up" in response.json()["detail"]


# ---------- The 2.5D stage ----------

from app.agents.code import stage as STAGE  # noqa: E402


@pytest.mark.skipif(not (STAGE.ASSET_ROOT / STAGE.CHARACTERS).exists(), reason="3D asset library not installed")
def test_stage_casts_models_and_ships_them(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "game_view", "2.5d")
    world = world_content()
    files = project.assemble(gdd_content(), world, {}, "4.7.2", _painted_art())
    data = json.loads(files["data/stage.json"])
    assert data["cast"]["enemies"]["walker"]["model"].startswith("Zombie_")
    assert 'rendering_method="forward_plus"' in files["project.godot"]
    project.write_project(files, tmp_path)
    for path in STAGE.binary_files(files):
        assert (tmp_path / path).stat().st_size > 0
    assert (tmp_path / "assets3d/characters" / f"{data['cast']['player']['model']}.fbx").exists()


def test_set_dressing_matches_props_and_skips_flat_ones():
    props = STAGE.dress(["prop_abandoned_car", "prop_street_lamp", "prop_puddle", "prop_mystery_thing"])
    assert props["prop_abandoned_car"]["model"].startswith("cars/")
    assert props["prop_street_lamp"]["glow"] is True
    assert "prop_puddle" not in props
    assert props["prop_mystery_thing"]["model"] == "survival/box-large"


@pytest.mark.skipif(godot.find_godot() is None or not (STAGE.ASSET_ROOT / STAGE.CHARACTERS).exists(), reason="needs Godot and the 3D library")
def test_real_game_with_stage_passes_smoke_test(monkeypatch):
    from tests.test_code import ENEMY_CODE, PLAYER_CODE, RULES_CODE

    monkeypatch.setattr(settings, "game_view", "2.5d")
    world = world_content()
    scripts = {project.PLAYER_PATH: PLAYER_CODE, project.RULES_PATH: RULES_CODE}
    for enemy in world["characters"]["enemies"]:
        scripts[project.enemy_path(enemy["id"])] = ENEMY_CODE
    result = godot.smoke_test(project.assemble(gdd_content(), world, scripts, "4.7.2", _painted_art()), 3)
    assert result.passed, [e.render() for e in result.errors] or result.log_tail
