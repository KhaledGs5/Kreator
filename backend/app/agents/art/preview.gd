extends SceneTree
## Headless level preview: composes each level from the art pack on the CPU (no window needed).
## Mirrors the game's level builder: tiled ground and zones, the same seeded prop scatter,
## upright sprites with shadows in depth order, then crops a camera-sized view around the player.
## Usage: godot --headless --path <project> --script res://preview.gd -- <out_dir>

const TILE := 64  # pixels per tile in the preview (the game shows 32-px tiles at 2x zoom)
const VIEW := Vector2i(1280, 720)
const SOLID := ["wall", "water"]
const OUTLINED := ["building", "wall", "safe_zone", "water", "hazard"]
const ZONE_COLORS := {
    "building": Color(0.36, 0.38, 0.5), "street": Color(0.26, 0.26, 0.3), "open": Color(0.22, 0.33, 0.24),
    "safe_zone": Color(0.33, 0.27, 0.62), "hazard": Color(0.55, 0.18, 0.22), "water": Color(0.17, 0.33, 0.6),
    "wall": Color(0.1, 0.1, 0.12), "objective": Color(0.58, 0.44, 0.17),
}

var world: Dictionary = {}
var art: Dictionary = {}
var cache: Dictionary = {}


func _init() -> void:
    var out_dir: String = OS.get_cmdline_user_args()[0]
    world = JSON.parse_string(FileAccess.get_file_as_string("res://data/world.json"))
    if FileAccess.file_exists("res://data/art.json"):
        art = JSON.parse_string(FileAccess.get_file_as_string("res://data/art.json"))
    var levels: Array = world.get("levels", [])
    for i in levels.size():
        var level: Dictionary = levels[i]
        var view := render_level(level)
        view.save_jpg(out_dir.path_join(str(level["id"]) + ".jpg"), 0.9)
        print("SHOT_OK " + str(level["id"]))
        if i == 0:
            view.blend_rect(night_overlay(), Rect2i(Vector2i.ZERO, VIEW), Vector2i.ZERO)
            view.save_jpg(out_dir.path_join(str(level["id"]) + "_night.jpg"), 0.9)
            print("SHOT_OK " + str(level["id"]) + "_night")
    quit()


## An art asset rasterized `width_tiles` wide (null when the pack has no such drawing).
func sprite(id: String, width_tiles: float) -> Image:
    var key := "%s@%s" % [id, width_tiles]
    if cache.has(key):
        return cache[key]
    var image: Image = null
    var path := "res://art/%s.svg" % id
    var painted := "res://art/%s.webp.b64" % id
    if FileAccess.file_exists(painted):
        # Painted art: WebP as base64 text; painted tiles cover more ground (data/art.json tile_spans).
        var span := float(art.get("tile_spans", {}).get(id, width_tiles))
        image = Image.new()
        if image.load_webp_from_buffer(Marshalls.base64_to_raw(FileAccess.get_file_as_string(painted))) != OK:
            image = null
        else:
            image.convert(Image.FORMAT_RGBA8)
            var width := int(span * TILE)
            image.resize(width, int(width * image.get_height() / float(image.get_width())), Image.INTERPOLATE_LANCZOS)
    elif FileAccess.file_exists(path):
        image = Image.new()
        if image.load_svg_from_string(FileAccess.get_file_as_string(path), width_tiles * TILE / 64.0) != OK:
            image = null
        else:
            image.convert(Image.FORMAT_RGBA8)
    cache[key] = image
    return image


func tiled(canvas: Image, rect: Rect2i, tile: Image, tint: Color) -> void:
    var source := tile
    if tint != Color.WHITE:
        source = tile.duplicate()
        for x in source.get_width():
            for y in source.get_height():
                source.set_pixel(x, y, source.get_pixel(x, y) * tint)
    var step := source.get_width()
    var y := rect.position.y
    while y < rect.end.y:
        var x := rect.position.x
        while x < rect.end.x:
            var size := Vector2i(mini(step, rect.end.x - x), mini(step, rect.end.y - y))
            canvas.blit_rect(source, Rect2i(Vector2i.ZERO, size), Vector2i(x, y))
            x += step
        y += step


func shadow(canvas: Image, at: Vector2i, radius: int) -> void:
    for dx in range(-radius, radius + 1):
        for dy in range(-radius / 2, radius / 2 + 1):
            if float(dx * dx) / (radius * radius) + float(dy * dy) / (radius * radius / 4.0) <= 1.0:
                var p := at + Vector2i(dx, dy)
                if p.x >= 0 and p.y >= 0 and p.x < canvas.get_width() and p.y < canvas.get_height():
                    canvas.set_pixelv(p, canvas.get_pixelv(p).darkened(0.3))


func outline(canvas: Image, rect: Rect2i) -> void:
    var dark := Color(0, 0, 0, 1)
    for t in 3:
        var r := rect.grow(1 - t)
        canvas.fill_rect(Rect2i(r.position, Vector2i(r.size.x, 1)), dark)
        canvas.fill_rect(Rect2i(Vector2i(r.position.x, r.end.y - 1), Vector2i(r.size.x, 1)), dark)
        canvas.fill_rect(Rect2i(r.position, Vector2i(1, r.size.y)), dark)
        canvas.fill_rect(Rect2i(Vector2i(r.end.x - 1, r.position.y), Vector2i(1, r.size.y)), dark)


func render_level(level: Dictionary) -> Image:
    var layout: Dictionary = level["layout"]
    var size := Vector2i(int(layout["grid_width"]), int(layout["grid_height"])) * TILE
    var canvas := Image.create(size.x, size.y, false, Image.FORMAT_RGBA8)
    canvas.fill(Color(0.16, 0.17, 0.19))
    var ground := sprite("tile_ground", 2.0)
    if ground != null:
        tiled(canvas, Rect2i(Vector2i.ZERO, size), ground, Color.WHITE)

    var outlines: Array = []
    for zone in layout.get("zones", []):
        var kind := str(zone["type"])
        var rect := Rect2i(int(zone["x"]) * TILE, int(zone["y"]) * TILE, int(zone["w"]) * TILE, int(zone["h"]) * TILE)
        var own := sprite("tile_" + kind, 2.0)
        if own != null:
            tiled(canvas, rect, own, Color.WHITE)
        elif ground != null:
            tiled(canvas, rect, ground, ZONE_COLORS.get(kind, Color.WHITE).lightened(0.45))
        else:
            canvas.fill_rect(rect, ZONE_COLORS.get(kind, Color(0.3, 0.3, 0.3)))
        if kind in OUTLINED:
            outlines.append(rect)
    for rect in outlines:
        outline(canvas, rect)

    # Upright things: [y, image, x] sorted by y, drawn bottom-centre on their spot.
    var things: Array = []
    scatter_props(level, things)
    var player_at := Vector2(size) / 2.0
    for p in layout.get("placements", []):
        var at := (Vector2(float(p["x"]), float(p["y"])) + Vector2(0.5, 0.5)) * TILE
        match str(p["kind"]):
            "player_spawn":
                player_at = at
                things.append([at, sprite("player", 1.5), true])
            "enemy_spawn":
                things.append([at, sprite("enemy_" + str(p["ref"]), 1.3), true])
            "npc":
                things.append([at, sprite("npc_" + str(p["ref"]), 1.5), true])
            "item", "resource":
                things.append([at, sprite("item_" + str(p["ref"]), 0.85), false])
    things.sort_custom(func(a, b): return a[0].y < b[0].y)
    for thing in things:
        var image: Image = thing[1]
        if image == null:
            continue
        var at: Vector2 = thing[0]
        if thing[2]:
            shadow(canvas, Vector2i(at) + Vector2i(0, 6), int(image.get_width() * 0.32))
        var lift := image.get_height() * (0.82 if thing[2] else 0.6)
        canvas.blend_rect(image, Rect2i(Vector2i.ZERO, image.get_size()), Vector2i(int(at.x - image.get_width() / 2.0), int(at.y - lift)))

    var origin := Vector2i((player_at - Vector2(VIEW) / 2.0).round())
    origin.x = clampi(origin.x, 0, maxi(0, size.x - VIEW.x))
    origin.y = clampi(origin.y, 0, maxi(0, size.y - VIEW.y))
    var view := Image.create(VIEW.x, VIEW.y, false, Image.FORMAT_RGBA8)
    view.fill(Color(0.08, 0.08, 0.1))
    view.blit_rect(canvas, Rect2i(origin, VIEW), Vector2i.ZERO)
    return view


## Same seed and order of random draws as the game's level builder, so props land in the same places.
func scatter_props(level: Dictionary, things: Array) -> void:
    var props: Dictionary = art.get("props", {})
    if props.is_empty():
        return
    var layout: Dictionary = level["layout"]
    var rng := RandomNumberGenerator.new()
    rng.seed = hash(str(level.get("id", "")))
    var busy: Array = []
    for placement in layout.get("placements", []):
        busy.append(Vector2(float(placement.get("x", 0)) + 0.5, float(placement.get("y", 0)) + 0.5))
    for zone in layout.get("zones", []):
        var choices: Array = props.get(str(zone.get("type", "")), [])
        if choices.is_empty():
            continue
        var x := float(zone.get("x", 0))
        var y := float(zone.get("y", 0))
        var w := float(zone.get("w", 1))
        var h := float(zone.get("h", 1))
        var count := mini(14, int(w * h / 10.0))
        for i in count:
            var choice: Dictionary = choices[rng.randi() % choices.size()]
            var size_tiles := float(choice.get("size", 1.0))
            var spot := Vector2(rng.randf_range(x + 0.5, x + w - 0.5), rng.randf_range(y + 0.5, y + h - 0.5))
            var crowded := false
            for other in busy:
                if spot.distance_to(other) < 1.2 + size_tiles * 0.5:
                    crowded = true
                    break
            if crowded:
                continue
            var image := sprite(str(choice.get("id", "")), size_tiles)
            if image == null:
                continue
            rng.randf()  # the game's flip draw
            rng.randf_range(0.88, 1.0)  # the game's shade draw
            things.append([spot * TILE, image, true])
            busy.append(spot)


func night_overlay() -> Image:
    var night := Color.html(str(art.get("lighting", {}).get("night_light", "#4a5070")))
    var overlay := Image.create(VIEW.x, VIEW.y, false, Image.FORMAT_RGBA8)
    overlay.fill(Color(night.r * 0.35, night.g * 0.35, night.b * 0.5, 0.62))
    return overlay
