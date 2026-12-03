extends Node3D
## The 2.5D view. The game plays out in 2D (physics, scripts, rules); this stage shows it as a 3D world
## seen from an angled camera: animated character models (data/stage.json picks them), painted ground,
## 3D walls and props, a city skyline around the level, real sun, shadows, fog, lamps and a flashlight.
## Every frame it mirrors the 2D characters and plays their animations: idle, walk, attack, shoot, hit, die.

const MODELS := "res://assets3d/"
const ANIMS := {
    "idle": "Idle", "walk": "Walk", "attack": "Punch", "shoot": "Shoot_OneHanded",
    "hit": "RecieveHit", "die": "Defeat", "pickup": "PickUp",
}
# Other names the same action has in other packs (the animal packs say Walking, Run, Death, Jump...).
const ALTERNATIVES := {
    "idle": ["Idle"], "walk": ["Walk", "Walking", "Run", "WalkSlow", "Jump"], "attack": ["Punch", "Bite", "Jump"],
    "shoot": ["Shoot_OneHanded", "Jump"], "hit": ["RecieveHit"], "die": ["Defeat", "Death"], "pickup": ["PickUp"],
}
const HAND_BONES := ["Fist.R", "Hand.R", "hand.R", "RightHand", "Hand_R"]
const CHARACTER_HEIGHT := 1.75  # metres
const WALL_HEIGHT := 1.25  # cut-away walls: low enough that the camera always sees over them
# Camera defaults; the Animation Director's "camera" in data/stage.json overrides them.
const CAMERA_PITCH := 42.0  # degrees down: faces and bodies read, not just heads
const CAMERA_DISTANCE := 11.3  # metres
const CAMERA_FOV := 38.0
const CAMERA_LEAD := 1.2  # metres towards the aim
const CAMERA_FOLLOW := 5.0

var level  # the 2D level this stage shows
var s := 1.5  # metres per tile
var camera: Camera3D
var sun: DirectionalLight3D
var environment: Environment
var _mood: Dictionary = {}
var _actors: Dictionary = {}  # instance id of a 2D node -> actor dictionary
var _templates: Dictionary = {}  # model path -> loaded scene (duplicated for each use)
var _lamps: Array = []
var _flashlight: SpotLight3D
var _time := 0.0
var _offset := Vector3.ZERO  # camera position relative to what it looks at
var _blockers: Array = []  # walls that fade out when they stand between the camera and the player
var _lead := CAMERA_LEAD
var _follow := CAMERA_FOLLOW
var _ranged := false  # the player holds a bow, spear or gun: aim marker, look-ahead camera
var _reticle: Node3D
var _aim_line: MeshInstance3D
var _last_shot := -10.0


func _ready() -> void:
    GameState.stage = self
    s = float(GameState.stage_data.get("scale", 1.5))
    _mood = GameState.atmosphere(str(level.data.get("id", "")))
    GameState.actor_event.connect(_on_actor_event)
    _build_environment()
    _build_ground()
    _build_walls()
    _build_props()
    _build_backdrop()
    var view: Dictionary = GameState.stage_data.get("camera", {})
    var pitch := deg_to_rad(float(view.get("pitch", CAMERA_PITCH)))
    var distance := float(view.get("distance", CAMERA_DISTANCE))
    _offset = Vector3(0.0, sin(pitch) * distance, cos(pitch) * distance)
    _lead = float(view.get("lead", CAMERA_LEAD))
    _follow = float(view.get("follow", CAMERA_FOLLOW))
    camera = Camera3D.new()
    camera.fov = float(view.get("fov", CAMERA_FOV))
    camera.far = 400.0
    add_child(camera)
    camera.make_current()
    _snap_camera()
    _ranged = _player_weapon() in ["bow", "spear", "pistol", "rifle"]
    if _ranged:
        _build_reticle()


func _exit_tree() -> void:
    if GameState.stage == self:
        GameState.stage = null
    for template in _templates.values():
        if template != null:
            (template as Node).free()
    _templates.clear()


# ---------- Coordinates ----------

func to3(point: Vector2, height: float = 0.0) -> Vector3:
    return Vector3(point.x / GameState.TILE * s, height, point.y / GameState.TILE * s)


func to2(point: Vector3) -> Vector2:
    return Vector2(point.x, point.z) / s * GameState.TILE


func screen_position(point: Vector2) -> Vector2:
    var at := to3(point, 1.0)
    if camera == null or camera.is_position_behind(at):
        return Vector2(-10000, -10000)
    return camera.unproject_position(at)


# ---------- Loading models (at runtime: no editor import needed) ----------

func _template(path: String) -> Node3D:
    if _templates.has(path):
        return _templates[path]
    var file := MODELS + path
    var result: Node3D = null
    if FileAccess.file_exists(file):
        var fbx := file.ends_with(".fbx")
        var doc: GLTFDocument = FBXDocument.new() if fbx else GLTFDocument.new()
        var state: GLTFState = FBXState.new() if fbx else GLTFState.new()
        if doc.append_from_file(ProjectSettings.globalize_path(file), state) == OK:
            result = doc.generate_scene(state) as Node3D
    _templates[path] = result
    return result


func _instance(path: String) -> Node3D:
    var template := _template(path)
    return template.duplicate() as Node3D if template != null else null


## Scale a model so its footprint is `width` metres wide (props) and return the scale used.
func _fit_width(model: Node3D, width: float) -> float:
    var box := _bounds(model)
    var size := maxf(box.size.x, box.size.z)
    var factor := width / size if size > 0.001 else 1.0
    model.scale = Vector3.ONE * factor
    return factor


## Props take their real-world size when the catalog knows it ("w" width or "h" height in metres),
## otherwise the width the art plan gave them.
func _fit_prop(model: Node3D, real, plan_width: float) -> void:
    if real is Array and (real as Array).size() == 2:
        var box := _bounds(model)
        var measure := maxf(box.size.x, box.size.z) if real[0] == "w" else box.size.y
        if measure > 0.001:
            model.scale = Vector3.ONE * (float(real[1]) / measure)
            return
    _fit_width(model, plan_width)


func _bounds(model: Node3D) -> AABB:
    var box := AABB()
    var first := true
    for mesh in model.find_children("*", "MeshInstance3D", true, false):
        var local: AABB = (model.global_transform.affine_inverse() * mesh.global_transform) * mesh.get_aabb() if model.is_inside_tree() else mesh.transform * mesh.get_aabb()
        box = local if first else box.merge(local)
        first = false
    return box


# ---------- World ----------

func _material(art_id: String, tint: Color, repeat: Vector2) -> StandardMaterial3D:
    var material := StandardMaterial3D.new()
    var tex: Texture2D = _even(GameState.texture(art_id))
    if tex != null:
        material.albedo_texture = tex
        material.albedo_color = tint
        material.uv1_scale = Vector3(repeat.x, repeat.y, 1.0)
        material.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS_ANISOTROPIC
        var lit: Texture2D = GameState.lit_texture(art_id)
        if lit is CanvasTexture and (lit as CanvasTexture).normal_texture != null:
            material.normal_enabled = true
            material.normal_texture = (lit as CanvasTexture).normal_texture
            material.normal_scale = 0.8
    else:
        material.albedo_color = tint
    material.roughness = 0.92
    return material


var _evened: Dictionary = {}


## Ground painted too dark (e.g. a "night" floor in an older art pack) is brightened to a middle tone:
## the stage's lights make day and night.
func _even(tex: Texture2D) -> Texture2D:
    if tex == null:
        return null
    if _evened.has(tex):
        return _evened[tex]
    var result := tex
    var image := tex.get_image()
    if image != null:
        var total := 0.0
        var count := 0
        for x in range(0, image.get_width(), maxi(1, image.get_width() / 12)):
            for y in range(0, image.get_height(), maxi(1, image.get_height() / 12)):
                total += image.get_pixel(x, y).get_luminance()
                count += 1
        var mean := total / maxf(1.0, float(count))
        if mean < 0.3:
            var copy := image.duplicate() as Image
            copy.adjust_bcs(clampf(0.34 / maxf(mean, 0.03), 1.0, 3.0), 1.0, 1.0)
            copy.generate_mipmaps()
            result = ImageTexture.create_from_image(copy)
    _evened[tex] = result
    return result


func _plane(rect: Rect2, height: float, material: Material) -> MeshInstance3D:
    var mesh := PlaneMesh.new()
    mesh.size = Vector2(rect.size.x, rect.size.y) / GameState.TILE * s
    var node := MeshInstance3D.new()
    node.mesh = mesh
    node.material_override = material
    node.position = to3(rect.get_center(), height)
    add_child(node)
    return node


func _build_ground() -> void:
    var layout: Dictionary = level.data.get("layout", {})
    var tiles := Vector2(float(layout.get("grid_width", 32)), float(layout.get("grid_height", 20)))
    var t := float(GameState.TILE)
    # The ground reaches well past the level so the camera never sees the edge of the world.
    var margin := 24.0
    var outer := Rect2(Vector2(-margin, -margin) * t, (tiles + Vector2(margin, margin) * 2.0) * t)
    var span := GameState.tile_span("tile_ground")
    _plane(outer, 0.0, _material("tile_ground", Color(0.82, 0.82, 0.85), outer.size / t / span))
    var order := 0
    for zone in layout.get("zones", []):
        order += 1
        var kind := str(zone.get("type", "open"))
        var rect := Rect2(Vector2(float(zone.get("x", 0)), float(zone.get("y", 0))) * t, Vector2(float(zone.get("w", 1)), float(zone.get("h", 1))) * t)
        var art_id := "tile_" + kind
        if GameState.texture(art_id) == null:
            art_id = "tile_ground"
        var tint := Color(0.55, 0.7, 1.0, 0.85) if kind == "water" else Color.WHITE
        var material := _material(art_id, tint, rect.size / t / GameState.tile_span(art_id))
        if kind == "water":
            material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
            material.roughness = 0.08
            material.metallic = 0.3
        _plane(rect, 0.004 * order, material)
        if kind == "wall":
            _blockers.append(_box(rect, WALL_HEIGHT * 1.3, _material("tile_wall" if GameState.texture("tile_wall") != null else art_id, Color(0.75, 0.75, 0.78), Vector2(rect.size.x / t, 1.0))))


func _box(rect: Rect2, height: float, material: Material) -> MeshInstance3D:
    var mesh := BoxMesh.new()
    mesh.size = Vector3(rect.size.x / GameState.TILE * s, height, rect.size.y / GameState.TILE * s)
    var node := MeshInstance3D.new()
    node.mesh = mesh
    node.material_override = material
    node.position = to3(rect.get_center(), height / 2.0)
    add_child(node)
    return node


func _build_walls() -> void:
    var art_id := "tile_wall" if GameState.texture("tile_wall") != null else "tile_building"
    for wall in level._walls:
        var r: Rect2 = wall
        var along := maxf(r.size.x, r.size.y) / GameState.TILE
        _blockers.append(_box(r, WALL_HEIGHT, _material(art_id, Color(0.8, 0.78, 0.76), Vector2(along * 0.5, 1.0))))


func _build_props() -> void:
    var dressing: Dictionary = GameState.stage_data.get("props", {})
    for prop in level.placed_props:
        var info: Dictionary = dressing.get(str(prop["id"]), {})
        if info.is_empty():
            continue
        var model := _instance(str(info["model"]) + ".glb")
        if model == null:
            continue
        add_child(model)
        _fit_prop(model, info.get("size"), float(prop["size"]) * s * 0.95)
        model.position = to3(prop["position"])
        model.rotation.y = (PI if prop["flip"] else 0.0) + float(hash(str(prop["position"])) % 7) * 0.25
        if info.get("glow", false):
            var lamp := OmniLight3D.new()
            lamp.light_color = Color(1.0, 0.78, 0.5)
            lamp.omni_range = 7.0
            lamp.shadow_enabled = false
            lamp.position = Vector3(0, _bounds(model).end.y * model.scale.y * 0.9 + 0.2, 0)
            lamp.light_energy = 0.0
            model.add_child(lamp)
            _lamps.append(lamp)


func _build_backdrop() -> void:
    # A ring of city buildings just outside the level, so it sits in a city instead of a void.
    var names: Array = GameState.stage_data.get("backdrop", [])
    if names.is_empty():
        return
    var layout: Dictionary = level.data.get("layout", {})
    var width := float(layout.get("grid_width", 32)) * s
    var depth := float(layout.get("grid_height", 20)) * s
    var rng := RandomNumberGenerator.new()
    rng.seed = hash(str(level.data.get("id", "")))
    var sides := [
        [Vector3(0, 0, -1), Vector3(1, 0, 0), width, Vector3(0, 0, -11.0)],
        [Vector3(-1, 0, 0), Vector3(0, 0, 1), depth, Vector3(-11.0, 0, 0)],
        [Vector3(1, 0, 0), Vector3(0, 0, 1), depth, Vector3(width + 11.0, 0, 0)],
    ]
    for side in sides:
        var along: Vector3 = side[1]
        var length: float = side[2]
        var at := -3.0
        while at < length + 3.0:
            var model := _instance(str(names[rng.randi() % names.size()]) + ".glb")
            if model == null:
                return
            add_child(model)
            var footprint := rng.randf_range(6.0, 9.0)
            _fit_width(model, footprint)
            model.position = side[3] + along * (at + footprint / 2.0)
            # Fronts (+Z) face into the level.
            model.look_at_from_position(model.position, model.position + side[0], Vector3.UP)
            at += footprint + rng.randf_range(0.3, 1.5)


func _build_environment() -> void:
    environment = Environment.new()
    environment.background_mode = Environment.BG_COLOR
    environment.background_color = Color(0.5, 0.55, 0.6)
    environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
    environment.ambient_light_color = Color(0.62, 0.66, 0.74)
    environment.ambient_light_energy = 0.55
    environment.tonemap_mode = Environment.TONE_MAPPER_ACES
    environment.tonemap_exposure = 1.05
    environment.ssao_enabled = true
    environment.ssao_radius = 1.2
    environment.ssao_intensity = 1.6
    environment.glow_enabled = true
    environment.glow_intensity = 0.6
    environment.glow_bloom = 0.08
    environment.fog_enabled = true
    environment.fog_light_color = Color(0.55, 0.58, 0.64)
    environment.fog_density = 0.0015 + float(_mood.get("fog", 0.12)) * 0.009
    environment.fog_sky_affect = 0.0
    var tint := str(_mood.get("tint", ""))
    if Color.html_is_valid(tint):
        environment.fog_light_color = environment.fog_light_color.lerp(Color.html(tint), 0.35)
    var world := WorldEnvironment.new()
    world.environment = environment
    add_child(world)
    sun = DirectionalLight3D.new()
    sun.rotation_degrees = Vector3(-52.0, -38.0, 0.0)
    sun.shadow_enabled = true
    sun.shadow_blur = 1.5
    sun.directional_shadow_max_distance = 60.0
    sun.light_color = GameState.art_color("day_light", Color(1.0, 0.96, 0.9)).lerp(Color(1.0, 0.95, 0.85), 0.5)
    add_child(sun)


# ---------- Characters ----------

func _character_model(node: Node) -> String:
    var cast: Dictionary = GameState.stage_data.get("cast", {})
    if node.is_in_group("player"):
        return str(cast.get("player", {}).get("model", "Casual_Male"))
    if node.is_in_group("enemies"):
        return str(cast.get("enemies", {}).get(str(node.get("enemy_id")), {}).get("model", "Zombie_Male"))
    if node.is_in_group("npcs"):
        return str(cast.get("npcs", {}).get(str(node.get("npc_id")), {}).get("model", "Casual_Male"))
    return ""


func _make_actor(node: Node) -> Dictionary:
    var name := _character_model(node)
    var root := Node3D.new()
    add_child(root)
    var moves := _moves(node)
    var actor := {"root": root, "node": node, "anim": null, "names": {}, "busy_until": 0.0, "dead": false, "state": "", "moves": moves}
    var model := _instance("characters/%s.fbx" % name)
    if model == null:
        var capsule := MeshInstance3D.new()
        capsule.mesh = CapsuleMesh.new()
        capsule.position.y = 0.9
        root.add_child(capsule)
        return actor
    root.add_child(model)
    # Sizes and turns measured per model (stage.py): people 1.75 m, animals their real size, all facing +Z.
    var info: Dictionary = GameState.stage_data.get("character_models", {}).get(name, {})
    model.scale = Vector3.ONE * float(info.get("scale", 1.75 / 3.28))
    model.rotation_degrees.y = float(info.get("yaw", 0.0))
    actor["animal"] = bool(info.get("animal", false))
    # Enemy types that share a model are told apart by colour, bigger ones by size.
    if node.is_in_group("enemies"):
        var tint := str(GameState.stage_data.get("cast", {}).get("enemies", {}).get(str(node.get("enemy_id")), {}).get("tint", "#ffffff"))
        if tint != "#ffffff" and Color.html_is_valid(tint):
            _tint(model, Color.html(tint))
        var size := float(node.get("size")) if node.get("size") != null else 0.4
        if not actor["animal"]:
            root.scale = Vector3.ONE * clampf(size / 0.4, 0.8, 1.8)
    # Animals are already their real size: only a small nudge, so a zebra never towers over a person.
    if actor["animal"]:
        root.scale *= clampf(float(moves.get("size", 1.0)), 0.8, 1.15)
    else:
        root.scale *= clampf(float(moves.get("size", 1.0)), 0.6, 2.5)
    var players := model.find_children("*", "AnimationPlayer", true, false)
    if not players.is_empty():
        var player: AnimationPlayer = players[0]
        actor["anim"] = player
        for key in ANIMS:
            # The Animation Director may pick another clip for an action (e.g. Walk_Carry to walk, Shoot to attack);
            # packs that name it differently fall back to their own name for it.
            var clip := str(moves.get(key, ANIMS[key]))
            for wanted in [clip] + ALTERNATIVES[key]:
                for full in player.get_animation_list():
                    if str(full).ends_with("|" + wanted) or str(full) == wanted:
                        actor["names"][key] = full
                        break
                if actor["names"].has(key):
                    break
        for key in ["idle", "walk"]:
            if actor["names"].has(key):
                player.get_animation(actor["names"][key]).loop_mode = Animation.LOOP_LINEAR
        _play(actor, "idle")
    var weapon := str(moves.get("weapon", "none"))
    if weapon != "none" and not actor["animal"]:
        actor["weapon"] = _weapon_mesh(weapon)
        root.add_child(actor["weapon"])
        actor["hand"] = _hand_bone(model)
        # Archers and gunners stand in their aiming pose when still.
        actor["aims"] = node.is_in_group("player") and weapon in ["bow", "pistol", "rifle"]
    if node.is_in_group("npcs"):
        var label := Label3D.new()
        label.text = str(node.get("display_name"))
        label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
        label.position.y = CHARACTER_HEIGHT + 0.45
        label.pixel_size = 0.006
        label.outline_size = 8
        root.add_child(label)
    if node.is_in_group("player"):
        _flashlight = SpotLight3D.new()
        _flashlight.position = Vector3(0, 1.3, 0.2)
        _flashlight.spot_range = 16.0
        _flashlight.spot_angle = 30.0
        _flashlight.shadow_enabled = true
        _flashlight.light_color = GameState.art_color("light_color", Color(1.0, 0.92, 0.78))
        _flashlight.light_energy = 0.0
        _flashlight.rotation_degrees = Vector3(-14.0, 180.0, 0.0)  # spotlights shine along -Z; the model faces +Z
        root.add_child(_flashlight)
        # A soft light around the player at night, so you never lose yourself in the dark.
        var aura := OmniLight3D.new()
        aura.name = "Aura"
        aura.position = Vector3(0, 2.2, 0)
        aura.omni_range = 3.5
        aura.light_energy = 0.0
        aura.light_color = Color(0.8, 0.85, 1.0)
        root.add_child(aura)
    return actor


func _squash(root: Node3D, first: Vector3, then: Vector3) -> void:
    var base: Vector3 = root.get_meta("base_scale", root.scale)
    root.set_meta("base_scale", base)
    var tween := root.create_tween()
    tween.tween_property(root, "scale", base * first, 0.07)
    tween.tween_property(root, "scale", base * then, 0.12)
    tween.tween_property(root, "scale", base, 0.2)


func _player_weapon() -> String:
    var moves: Variant = GameState.stage_data.get("moves", {}).get("player", {})
    return str((moves as Dictionary).get("weapon", "none")) if moves is Dictionary else "none"


## How this character moves (the Animation Director's choices), by player / enemy id / NPC id.
func _moves(node: Node) -> Dictionary:
    var all: Dictionary = GameState.stage_data.get("moves", {})
    var key := "player"
    if node.is_in_group("enemies"):
        key = str(node.get("enemy_id"))
    elif node.is_in_group("npcs"):
        key = str(node.get("npc_id"))
    var found: Variant = all.get(key, {})
    return found if found is Dictionary else {}


func _tint(model: Node3D, color: Color) -> void:
    for mesh in model.find_children("*", "MeshInstance3D", true, false):
        var m: MeshInstance3D = mesh
        for i in m.mesh.get_surface_count():
            var material := m.get_active_material(i)
            if material is StandardMaterial3D:
                var copy: StandardMaterial3D = material.duplicate()
                copy.albedo_color = copy.albedo_color * color
                m.set_surface_override_material(i, copy)


func _play(actor: Dictionary, key: String, one_shot: bool = false, speed: float = 1.0) -> void:
    var player: AnimationPlayer = actor["anim"]
    if player == null:
        return
    var full: String = actor["names"].get(key, "")
    if full == "":
        return
    if one_shot:
        player.speed_scale = 1.0
        player.play(full, 0.08, speed)
        actor["busy_until"] = _time + player.get_animation(full).length / maxf(speed, 0.01) * 0.92
    else:
        if player.current_animation != full:
            player.play(full, 0.2)
        player.speed_scale = speed  # walk faster or slower with the character's speed
    actor["state"] = key


func _on_actor_event(node: Node, kind: String) -> void:
    var id := node.get_instance_id()
    if not _actors.has(id):
        return
    var actor: Dictionary = _actors[id]
    if actor["dead"]:
        return
    var pace := clampf(float(actor.get("moves", {}).get("action_speed", 1.0)), 0.5, 2.5)
    var root3: Node3D = actor["root"]
    match kind:
        "attack":
            _play(actor, "attack", true, 1.6 * pace)
            if actor.get("weapon") != null and str(actor.get("moves", {}).get("weapon", "")) in ["knife", "sword", "axe", "club"]:
                _slash(root3)
        "shoot":
            _play(actor, "shoot", true, 1.8 * pace)
            actor["shot_at"] = _time
            if node.is_in_group("player"):
                _last_shot = _time
            if actor.get("weapon") != null and str(actor.get("moves", {}).get("weapon", "")) == "spear":
                _wind_up(actor)
        "hit":
            if _time >= float(actor["busy_until"]) or actor["state"] == "walk":
                _play(actor, "hit", true, 1.8 * pace)
            _burst(root3.global_position + Vector3(0, 0.6 * root3.scale.y, 0), Color(0.7, 0.08, 0.06), 14, 2.2)
            _burst(root3.global_position + Vector3(0, 0.15, 0), Color(0.55, 0.45, 0.3), 10, 1.4)
            _flinch(actor)
        "jump":
            # Crouch, then stretch upward as it leaves the ground (the packs have no jump clip).
            _squash(actor["root"], Vector3(1.12, 0.82, 1.12), Vector3(0.94, 1.1, 0.94))
            _play(actor, "idle")
        "land":
            _squash(actor["root"], Vector3(1.14, 0.84, 1.14), Vector3.ONE)
        "die":
            actor["dead"] = true
            _play(actor, "die", true, 1.0)
            _burst(root3.global_position + Vector3(0, 0.5, 0), Color(0.65, 0.07, 0.05), 26, 3.0)
            _burst(root3.global_position + Vector3(0, 0.1, 0), Color(0.6, 0.5, 0.35), 22, 2.2)
            _shake = 0.35
            if node.is_in_group("enemies") and _time - _last_shot < 2.5 and not GameState.playtest:
                # A kill from the player's shot: a heartbeat of slow motion.
                Engine.time_scale = 0.3
                get_tree().create_timer(0.4, true, false, true).timeout.connect(func(): Engine.time_scale = 1.0)
            if not actor["names"].has("die"):
                # No death clip in this pack: the body topples onto its side.
                var fall := (actor["root"] as Node3D).create_tween()
                fall.tween_property(actor["root"], "rotation:z", PI / 2.0, 0.45).set_trans(Tween.TRANS_QUAD).set_ease(Tween.EASE_IN)
            # The 2D body is freed now; the 3D one stays down for a while, then sinks away.
            var root: Node3D = actor["root"]
            var tween := root.create_tween()
            tween.tween_interval(3.5)
            tween.tween_property(root, "position:y", -1.2, 1.5)
            tween.tween_callback(root.queue_free)
            _actors.erase(id)


var _shake := 0.0


## A quick burst of particles (blood, dust) at a point in the world.
func _burst(at: Vector3, color: Color, amount: int, speed: float) -> void:
    var p := CPUParticles3D.new()
    p.one_shot = true
    p.emitting = false
    p.amount = amount
    p.lifetime = 0.7
    p.explosiveness = 0.95
    p.direction = Vector3(0, 1, 0)
    p.spread = 70.0
    p.initial_velocity_min = speed * 0.5
    p.initial_velocity_max = speed
    p.gravity = Vector3(0, -9.0, 0)
    p.scale_amount_min = 0.6
    p.scale_amount_max = 1.2
    var mesh := SphereMesh.new()
    mesh.radius = 0.045
    mesh.height = 0.09
    var material := StandardMaterial3D.new()
    material.albedo_color = color
    material.roughness = 0.6
    mesh.material = material
    p.mesh = mesh
    add_child(p)
    p.global_position = at
    p.emitting = true
    get_tree().create_timer(1.6).timeout.connect(p.queue_free)


## Struck: a jolt backwards and a squash (animals have no hit clip).
func _flinch(actor: Dictionary) -> void:
    var model: Node3D = null
    for child in (actor["root"] as Node3D).get_children():
        if child is Node3D and child.get_class() == "Node3D":
            model = child
            break
    if model == null:
        return
    var base: Vector3 = model.get_meta("base_scale", model.scale)
    model.set_meta("base_scale", base)
    var tween := model.create_tween()
    tween.tween_property(model, "position:z", -0.25, 0.06)
    tween.parallel().tween_property(model, "scale", base * Vector3(1.12, 0.86, 1.12), 0.06)
    tween.tween_property(model, "position:z", 0.0, 0.22)
    tween.parallel().tween_property(model, "scale", base, 0.22)


## A knife or blade swing: a pale arc sweeps in front of the character.
func _slash(root: Node3D) -> void:
    var arc := MeshInstance3D.new()
    var mesh := ArrayMesh.new()
    var points := PackedVector3Array()
    var steps := 12
    for i in steps + 1:
        var a := lerpf(-1.1, 1.1, i / float(steps))
        points.append(Vector3(sin(a) * 0.55, 0.95, cos(a) * 0.55 + 0.25))
        points.append(Vector3(sin(a) * 1.05, 1.05, cos(a) * 1.05 + 0.25))
    var arrays := []
    arrays.resize(Mesh.ARRAY_MAX)
    arrays[Mesh.ARRAY_VERTEX] = points
    mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLE_STRIP, arrays)
    arc.mesh = mesh
    var material := StandardMaterial3D.new()
    material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
    material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
    material.cull_mode = BaseMaterial3D.CULL_DISABLED
    material.albedo_color = Color(1, 1, 1, 0.8)
    arc.material_override = material
    root.add_child(arc)
    var tween := arc.create_tween()
    tween.tween_property(material, "albedo_color:a", 0.0, 0.22).set_delay(0.05)
    tween.parallel().tween_property(arc, "rotation:y", -0.6, 0.27)
    tween.tween_callback(arc.queue_free)


## Throwing: the held weapon draws back, then snaps forward as it leaves the hand.
func _wind_up(actor: Dictionary) -> void:
    actor["throw_until"] = _time + 0.28
    actor["throw_start"] = _time


## A weapon to hold, built from simple shapes (metres): it reads clearly from the game camera.
func _weapon_mesh(kind: String) -> Node3D:
    if kind == "bow":
        return _bow()
    var holder := Node3D.new()
    var wood := StandardMaterial3D.new()
    wood.albedo_color = Color(0.45, 0.3, 0.16)
    var metal := StandardMaterial3D.new()
    metal.albedo_color = Color(0.82, 0.84, 0.88)
    metal.metallic = 0.8
    metal.roughness = 0.3
    var parts := []  # [mesh, material, position, rotation_degrees]
    match kind:
        "spear":
            parts = [[_cylinder(0.025, 1.7), wood, Vector3(0, 0.55, 0), Vector3.ZERO],
                     [_cone(0.06, 0.22), metal, Vector3(0, 1.5, 0), Vector3.ZERO]]
        "knife", "sword":
            var blade := 0.32 if kind == "knife" else 0.85
            parts = [[_box_mesh(Vector3(0.05, 0.14, 0.05)), wood, Vector3(0, -0.02, 0), Vector3.ZERO],
                     [_box_mesh(Vector3(0.05, blade, 0.012)), metal, Vector3(0, 0.05 + blade / 2.0, 0), Vector3.ZERO]]
        "axe":
            parts = [[_cylinder(0.025, 0.75), wood, Vector3(0, 0.2, 0), Vector3.ZERO],
                     [_box_mesh(Vector3(0.22, 0.16, 0.02)), metal, Vector3(0.09, 0.52, 0), Vector3.ZERO]]
        "club", "torch":
            parts = [[_cylinder(0.04, 0.8), wood, Vector3(0, 0.25, 0), Vector3.ZERO]]
        "bow":
            parts = [[_box_mesh(Vector3(0.03, 1.2, 0.03)), wood, Vector3(0, 0.3, 0), Vector3.ZERO]]
        _:
            parts = [[_box_mesh(Vector3(0.06, 0.12, 0.3)), metal, Vector3(0, 0, 0.1), Vector3.ZERO]]
    for part in parts:
        var mesh := MeshInstance3D.new()
        mesh.mesh = part[0]
        mesh.material_override = part[1]
        mesh.position = part[2]
        mesh.rotation_degrees = part[3]
        holder.add_child(mesh)
    if kind == "torch":
        var flame := OmniLight3D.new()
        flame.light_color = Color(1.0, 0.6, 0.25)
        flame.omni_range = 4.0
        flame.light_energy = 1.4
        flame.position = Vector3(0, 0.7, 0)
        holder.add_child(flame)
    return holder


const BOW_RADIUS := 0.72
const BOW_SPAN := 0.85  # radians of arc either side of the grip


## A curved bow (grip at the origin, shooting along +Z): two bending limbs, a string that draws back
## with the arrow on it. _draw_bow sets how far it is drawn.
func _bow() -> Node3D:
    var holder := Node3D.new()
    var wood := StandardMaterial3D.new()
    wood.albedo_color = Color(0.4, 0.24, 0.11)
    wood.roughness = 0.65
    var steps := 12
    for i in steps:
        var a0 := lerpf(-BOW_SPAN, BOW_SPAN, i / float(steps))
        var a1 := lerpf(-BOW_SPAN, BOW_SPAN, (i + 1) / float(steps))
        var limb := MeshInstance3D.new()
        limb.mesh = _cylinder(0.032 - absf(a0 + a1) * 0.009, 1.0)
        limb.material_override = wood
        _stretch(limb, _bow_point(a0), _bow_point(a1), 0.012)
        holder.add_child(limb)
    var leather := StandardMaterial3D.new()
    leather.albedo_color = Color(0.16, 0.1, 0.07)
    var grip := MeshInstance3D.new()
    grip.mesh = _cylinder(0.04, 0.17)
    grip.material_override = leather
    holder.add_child(grip)
    var cord := StandardMaterial3D.new()
    cord.albedo_color = Color(0.95, 0.93, 0.85)
    cord.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
    for part in ["StringTop", "StringBottom"]:
        var line := MeshInstance3D.new()
        line.name = part
        line.mesh = _cylinder(0.006, 1.0)
        line.material_override = cord
        holder.add_child(line)
    var nocked := _arrow()
    nocked.name = "Nocked"
    holder.add_child(nocked)
    _draw_bow(holder, 0.0, 0.0)
    return holder


func _bow_point(a: float) -> Vector3:
    return Vector3(0.0, BOW_RADIUS * sin(a), BOW_RADIUS * (cos(a) - 1.0))


## Draw the string back (pull 0..1, the arrow riding on it); wobble makes a released string quiver.
func _draw_bow(bow: Node3D, pull: float, wobble: float) -> void:
    var top := _bow_point(BOW_SPAN)
    var bottom := _bow_point(-BOW_SPAN)
    var nock := Vector3(wobble, 0.0, top.z - 0.02 - pull * 0.55)
    _stretch(bow.get_node("StringTop"), top, nock)
    _stretch(bow.get_node("StringBottom"), bottom, nock)
    (bow.get_node("Nocked") as Node3D).position = nock


## Place a unit-tall cylinder so it runs from a to b.
func _stretch(node: Node3D, a: Vector3, b: Vector3, extra: float = 0.0) -> void:
    var along := b - a
    var length := along.length()
    if length < 0.0001:
        return
    var dir := along / length
    var axis := Vector3.UP.cross(dir)
    var turn := Basis() if axis.length() < 0.0001 else Basis(axis.normalized(), Vector3.UP.angle_to(dir))
    node.transform = Transform3D(turn * Basis.from_scale(Vector3(1.0, length + extra, 1.0)), (a + b) / 2.0)


## An arrow pointing along +Z, its nock at the origin: shaft, steel head, red fletching.
func _arrow() -> Node3D:
    var arrow := Node3D.new()
    var wood := StandardMaterial3D.new()
    wood.albedo_color = Color(0.78, 0.62, 0.4)
    var steel := StandardMaterial3D.new()
    steel.albedo_color = Color(0.85, 0.87, 0.9)
    steel.metallic = 0.8
    steel.roughness = 0.25
    var feather := StandardMaterial3D.new()
    feather.albedo_color = Color(0.85, 0.15, 0.12)
    feather.cull_mode = BaseMaterial3D.CULL_DISABLED
    var parts := [[_cylinder(0.011, 0.8), wood, Vector3(0, 0, 0.4), Vector3(90, 0, 0)],
                  [_cone(0.03, 0.1), steel, Vector3(0, 0, 0.84), Vector3(90, 0, 0)],
                  [_box_mesh(Vector3(0.004, 0.07, 0.15)), feather, Vector3(0, 0, 0.1), Vector3.ZERO],
                  [_box_mesh(Vector3(0.07, 0.004, 0.15)), feather, Vector3(0, 0, 0.1), Vector3.ZERO]]
    for part in parts:
        var mesh := MeshInstance3D.new()
        mesh.mesh = part[0]
        mesh.material_override = part[1]
        mesh.position = part[2]
        mesh.rotation_degrees = part[3]
        arrow.add_child(mesh)
    return arrow


## Does the player carry ammo of this kind? (Games without such an item never run out.)
func _has_ammo(word: String) -> bool:
    var any := false
    for item in GameState.world.get("items", []) + GameState.world.get("starting_inventory", []):
        if word in str(item):
            any = true
            if GameState.item_count(str(item)) > 0:
                return true
    return not any


func _cylinder(radius: float, height: float) -> CylinderMesh:
    var m := CylinderMesh.new()
    m.top_radius = radius
    m.bottom_radius = radius
    m.height = height
    return m


func _cone(radius: float, height: float) -> CylinderMesh:
    var m := CylinderMesh.new()
    m.top_radius = 0.0
    m.bottom_radius = radius
    m.height = height
    return m


func _box_mesh(size: Vector3) -> BoxMesh:
    var m := BoxMesh.new()
    m.size = size
    return m


func _hand_bone(model: Node3D) -> Array:
    for found in model.find_children("*", "Skeleton3D", true, false):
        var skeleton: Skeleton3D = found
        for name in HAND_BONES:
            var bone := skeleton.find_bone(name)
            if bone >= 0:
                return [skeleton, bone]
    return []


## Keep a held weapon in the right hand (where the hand is drawn), upright and tilted with the body.
func _hold_weapon(actor: Dictionary) -> void:
    var weapon: Node3D = actor.get("weapon")
    if weapon == null:
        return
    var root: Node3D = actor["root"]
    var hand: Array = actor.get("hand", [])
    var at := root.global_position + root.global_basis * Vector3(-0.32, 0.95, 0.12)
    if hand.size() == 2:
        var skeleton: Skeleton3D = hand[0]
        at = skeleton.global_transform * skeleton.get_bone_global_pose(hand[1]).origin
    weapon.global_position = at
    if str(actor.get("moves", {}).get("weapon", "")) == "bow":
        weapon.global_rotation = Vector3(0.0, root.global_rotation.y, deg_to_rad(-10.0))
        var since := _time - float(actor.get("shot_at", -10.0))
        var loaded: bool = not actor["node"].is_in_group("player") or _has_ammo("arrow")
        var goal := 1.0 if actor["state"] == "aim" else 0.25
        var pull := float(actor.get("pull", 0.0))
        pull = 0.0 if since < 0.14 else move_toward(pull, goal, get_process_delta_time() * 1.8)
        if not loaded:
            pull = 0.0
        actor["pull"] = pull
        var wobble := sin(since * 90.0) * 0.03 * (1.0 - since / 0.35) if since < 0.35 else 0.0
        _draw_bow(weapon, pull, wobble)
        (weapon.get_node("Nocked") as Node3D).visible = loaded and since > 0.3
        return
    var tilt := 18.0
    var throw_until := float(actor.get("throw_until", 0.0))
    if _time < throw_until:
        # Draw back (tilt away), then snap forward over the throw.
        var k := clampf((_time - float(actor.get("throw_start", 0.0))) / 0.28, 0.0, 1.0)
        tilt = lerpf(-55.0, 85.0, k * k)
    weapon.global_rotation = Vector3(deg_to_rad(tilt), root.global_rotation.y, 0.0)
    # A thrown spear has left the hand: it shows again once picked up.
    var kind := str(actor.get("moves", {}).get("weapon", ""))
    if kind == "spear" and actor["node"].is_in_group("player"):
        weapon.visible = GameState.item_count("spear") > 0 or not ("spear" in GameState.world.get("items", [])) or _time < throw_until


func _sync_actor(node: Node2D, actor: Dictionary, delta: float) -> void:
    var root: Node3D = actor["root"]
    var ground := to3(node.global_position)
    var flat := Vector3(root.position.x, 0.0, root.position.z)
    flat = flat.lerp(ground, minf(1.0, delta * 20.0)) if flat != Vector3.ZERO else ground
    # Jumps lift the model off the ground (the 2D game tracks the height in tiles).
    var air: float = float(node.get("air")) if node.get("air") != null else 0.0
    root.position = flat + Vector3(0.0, air * s, 0.0)
    var velocity: Vector2 = node.get("velocity") if node.get("velocity") != null else Vector2.ZERO
    var heading := Vector2.ZERO
    var busy := _time < float(actor["busy_until"])
    if node.is_in_group("player"):
        # Twin-stick facing: walk where you go, turn to your aim to attack or shoot, and face the aim when still.
        var aim: Vector2 = node.get("facing")
        heading = aim if busy or velocity.length() <= 5.0 else velocity
    elif velocity.length() > 5.0:
        heading = velocity
    elif level.player != null and is_instance_valid(level.player):
        var to_player: Vector2 = level.player.global_position - node.global_position
        if to_player.length() < GameState.TILE * 6.0:
            heading = to_player
    # Fleeing animals look where they run; nothing else changes here.
    if heading.length() > 0.01:
        var target := atan2(heading.x, heading.y)
        root.rotation.y = lerp_angle(root.rotation.y, target, minf(1.0, delta * 12.0))
    _hold_weapon(actor)
    if busy:
        return
    var speed := velocity.length()
    if speed > 5.0:
        # Strides keep pace with the ground (the walk cycle covers about 1.4 m at speed 1).
        var stride := clampf(float(actor.get("moves", {}).get("walk_speed", 1.0)), 0.5, 2.0)
        _play(actor, "walk", false, clampf(speed / GameState.TILE * s / 1.4 * stride, 0.4, 3.0))
    elif actor.get("aims", false) and actor["names"].has("shoot"):
        _hold_pose(actor, "shoot", AIM_FRAME)
    else:
        _play(actor, "idle")


const AIM_FRAME := 0.42  # how far into the shoot clip the arm is raised and level


## Hold one frame of a clip (the arm raised to aim) until the character moves again.
func _hold_pose(actor: Dictionary, key: String, at: float) -> void:
    var player: AnimationPlayer = actor["anim"]
    var full: String = actor["names"][key]
    if actor["state"] != "aim" or player.current_animation != full:
        player.play(full, 0.15)
        player.seek(player.get_animation(full).length * at, true)
    player.speed_scale = 0.0
    actor["state"] = "aim"


# ---------- Things ----------

func _make_thing(node: Node) -> Dictionary:
    var root := Node3D.new()
    add_child(root)
    var thing := {"root": root, "node": node, "dead": false, "spin": null}
    if node.is_in_group("pickups") and ("spear" in str(node.get("item")) or "arrow" in str(node.get("item"))):
        # A spear or arrow where it landed: stuck in the ground at an angle.
        var arrow := "arrow" in str(node.get("item"))
        var stuck := _arrow() if arrow else _weapon_mesh("spear")
        stuck.rotation_degrees = Vector3(60 if arrow else 28, randf() * 360.0, 0)
        stuck.position.y = 0.42 if arrow else -0.35
        if arrow:
            stuck.scale = Vector3.ONE * 1.3
        root.add_child(stuck)
        var glint := OmniLight3D.new()
        glint.light_color = Color(1.0, 0.9, 0.6)
        glint.omni_range = 1.6
        glint.light_energy = 0.6
        glint.position.y = 0.8
        root.add_child(glint)
    elif node.is_in_group("pickups"):
        var tex: Texture2D = GameState.texture("item_" + str(node.get("item")))
        if tex != null:
            var sprite := Sprite3D.new()
            sprite.texture = tex
            sprite.billboard = BaseMaterial3D.BILLBOARD_FIXED_Y
            sprite.pixel_size = 0.75 / float(tex.get_width())
            sprite.position.y = 0.55
            sprite.shaded = false
            root.add_child(sprite)
            thing["spin"] = sprite
        else:
            var gem := MeshInstance3D.new()
            gem.mesh = PrismMesh.new()
            gem.scale = Vector3.ONE * 0.35
            gem.position.y = 0.5
            root.add_child(gem)
            thing["spin"] = gem
        var glow := OmniLight3D.new()
        glow.light_color = Color(1.0, 0.85, 0.4)
        glow.omni_range = 2.0
        glow.light_energy = 0.8
        glow.position.y = 0.6
        root.add_child(glow)
    elif node.is_in_group("markers"):
        var color: Color = node.get("color")
        var ring := MeshInstance3D.new()
        var torus := TorusMesh.new()
        torus.inner_radius = 0.55
        torus.outer_radius = 0.7
        ring.mesh = torus
        var glow_mat := StandardMaterial3D.new()
        glow_mat.albedo_color = color
        glow_mat.emission_enabled = true
        glow_mat.emission = color
        glow_mat.emission_energy_multiplier = 2.0
        ring.material_override = glow_mat
        ring.position.y = 0.05
        root.add_child(ring)
        var gem := MeshInstance3D.new()
        gem.mesh = PrismMesh.new()
        gem.material_override = glow_mat
        gem.scale = Vector3(0.35, 0.45, 0.35)
        gem.position.y = 1.4
        root.add_child(gem)
        thing["spin"] = gem
        var label := Label3D.new()
        label.text = str(node.get("text"))
        label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
        label.position.y = 2.1
        label.pixel_size = 0.006
        label.outline_size = 8
        root.add_child(label)
        var light := OmniLight3D.new()
        light.light_color = color
        light.omni_range = 3.5
        light.light_energy = 1.2
        light.position.y = 1.0
        root.add_child(light)
    elif node.is_in_group("projectiles") and str(node.get("target_group")) == "enemies" and _player_weapon() == "bow":
        var arrow := _arrow()
        arrow.scale = Vector3.ONE * 1.4
        arrow.position.z = -0.6
        var turn := Node3D.new()
        turn.position.y = 1.25
        var heading: Vector2 = node.get("direction") if node.get("direction") != null else Vector2.DOWN
        turn.rotation.y = atan2(heading.x, heading.y)  # point along the shot from the first frame
        turn.add_child(arrow)
        root.add_child(turn)
        thing["aim"] = turn
        thing["flat"] = true
        var trail := CPUParticles3D.new()
        trail.local_coords = false
        trail.amount = 70
        trail.lifetime = 0.45
        trail.gravity = Vector3.ZERO
        trail.initial_velocity_min = 0.0
        trail.initial_velocity_max = 0.0
        var dot := SphereMesh.new()
        dot.radius = 0.035
        dot.height = 0.07
        var glow := StandardMaterial3D.new()
        glow.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
        glow.albedo_color = Color(1.0, 0.92, 0.7)
        glow.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
        dot.material = glow
        trail.mesh = dot
        var fade := Curve.new()
        fade.add_point(Vector2(0, 1))
        fade.add_point(Vector2(1, 0))
        trail.scale_amount_curve = fade
        trail.position.y = 1.25
        root.add_child(trail)
        thing["trail"] = trail
    elif node.is_in_group("projectiles") and str(node.get("target_group")) == "enemies" and _player_weapon() == "spear":
        # The player's thrown spear or arrow: a shaft with a point, turned along its flight in _process.
        var shaft := _weapon_mesh("spear")
        shaft.rotation_degrees = Vector3(90, 0, 0)
        shaft.scale = Vector3.ONE * (1.0 if _player_weapon() == "spear" else 0.6)
        var turn := Node3D.new()
        turn.position.y = 1.2
        turn.add_child(shaft)
        root.add_child(turn)
        thing["aim"] = turn
        thing["born"] = _time
    elif node.is_in_group("projectiles"):
        var bullet := MeshInstance3D.new()
        var sphere := SphereMesh.new()
        sphere.radius = 0.09
        sphere.height = 0.18
        bullet.mesh = sphere
        var hot := StandardMaterial3D.new()
        hot.emission_enabled = true
        hot.emission = Color(1.0, 0.8, 0.4)
        hot.emission_energy_multiplier = 4.0
        bullet.material_override = hot
        bullet.position.y = 1.1
        root.add_child(bullet)
    elif node.is_in_group("barricades"):
        var model := _instance("survival/fence-fortified.glb")
        if model != null:
            root.add_child(model)
            _fit_width(model, s * 1.1)
        else:
            var box := MeshInstance3D.new()
            box.mesh = BoxMesh.new()
            box.scale = Vector3(1.2, 1.0, 0.3)
            box.position.y = 0.5
            root.add_child(box)
    return thing


# ---------- Every frame ----------

func _process(delta: float) -> void:
    _time += delta
    var seen := {}
    for group in ["player", "enemies", "npcs"]:
        for node in get_tree().get_nodes_in_group(group):
            if not is_instance_valid(node) or not (node is Node2D):
                continue
            var id: int = node.get_instance_id()
            seen[id] = true
            if not _actors.has(id):
                _actors[id] = _make_actor(node)
            _sync_actor(node, _actors[id], delta)
    for group in ["pickups", "markers", "projectiles", "barricades"]:
        for node in get_tree().get_nodes_in_group(group):
            if not is_instance_valid(node) or not (node is Node2D) or not node.is_inside_tree():
                continue
            var id: int = node.get_instance_id()
            seen[id] = true
            if not _actors.has(id):
                _actors[id] = _make_thing(node)
            var thing: Dictionary = _actors[id]
            var was: Vector3 = (thing["root"] as Node3D).position
            (thing["root"] as Node3D).position = to3((node as Node2D).global_position)
            if thing.get("aim") != null and was != Vector3.ZERO:
                var flight: Vector3 = (thing["root"] as Node3D).position - was
                if flight.length() > 0.001:
                    (thing["aim"] as Node3D).rotation.y = atan2(flight.x, flight.z)
                # A thrown spear rises and dips along an arc, point first (arrows fly flat).
                if thing.get("flat", false):
                    continue
                var age := _time - float(thing.get("born", _time))
                var k := clampf(age / 0.9, 0.0, 1.0)
                (thing["aim"] as Node3D).position.y = 1.2 + sin(k * PI) * 0.55
                (thing["aim"] as Node3D).rotation.x = lerpf(-0.35, 0.45, k)
            if thing.get("spin") != null:
                var spin: Node3D = thing["spin"]
                spin.rotation.y += delta * 1.6
                spin.position.y = (1.4 if node.is_in_group("markers") else 0.55) + sin(_time * 3.0) * 0.08
    for id in _actors.keys():
        if not seen.has(id):
            var gone: Dictionary = _actors[id]
            if gone.get("trail") != null and is_instance_valid(gone["trail"]):
                var trail: CPUParticles3D = gone["trail"]
                var keep := trail.global_position
                trail.get_parent().remove_child(trail)
                add_child(trail)
                trail.global_position = keep
                trail.emitting = false
                get_tree().create_timer(0.6).timeout.connect(trail.queue_free)
            if is_instance_valid(gone["root"]):
                (gone["root"] as Node3D).queue_free()
            _actors.erase(id)
    _update_light(delta)
    _fade_blockers(delta)
    _update_reticle(delta)
    _follow_camera(delta)


func _physics_process(_delta: float) -> void:
    # Aim where the mouse points on the ground.
    var player = level.player
    if player == null or not is_instance_valid(player) or camera == null or GameState.playtest:
        return
    var mouse := get_viewport().get_mouse_position()
    var from := camera.project_ray_origin(mouse)
    var direction := camera.project_ray_normal(mouse)
    if absf(direction.y) > 0.0001:
        var hit := from + direction * (-from.y / direction.y)
        player.aim_target = to2(hit)


func _update_light(delta: float) -> void:
    var night := GameState.is_night
    var sun_power := 0.45 + 0.85 * clampf(float(_mood.get("sun", 0.5)), 0.0, 1.0)
    sun.light_energy = lerpf(sun.light_energy, 0.32 if night else sun_power, minf(1.0, delta * 1.5))
    sun.light_color = sun.light_color.lerp(Color(0.55, 0.62, 0.9) if night else Color(1.0, 0.95, 0.86), minf(1.0, delta))
    environment.ambient_light_energy = lerpf(environment.ambient_light_energy, 0.34 if night else 0.55, minf(1.0, delta * 1.5))
    var night_sky := GameState.art_color("night_light", Color(0.12, 0.14, 0.24)).darkened(0.6)
    environment.background_color = environment.background_color.lerp(night_sky if night else Color(0.5, 0.55, 0.6), minf(1.0, delta))
    environment.fog_light_color = environment.fog_light_color.lerp(Color(0.08, 0.1, 0.16) if night else Color(0.55, 0.58, 0.64), minf(1.0, delta))
    for lamp in _lamps:
        (lamp as OmniLight3D).light_energy = lerpf((lamp as OmniLight3D).light_energy, 2.2 if night else 0.0, minf(1.0, delta * 2.0))
    var player = level.player
    if _flashlight != null and player != null and is_instance_valid(player):
        var on: bool = night or bool(player.get("light_on"))
        _flashlight.light_energy = lerpf(_flashlight.light_energy, 3.0 if on else 0.0, minf(1.0, delta * 5.0))
        var aura := _flashlight.get_parent().get_node_or_null("Aura") as OmniLight3D
        if aura != null:
            aura.light_energy = lerpf(aura.light_energy, 0.7 if night else 0.0, minf(1.0, delta * 3.0))


## Walls between the camera and the player turn see-through, so the player is never hidden.
func _fade_blockers(delta: float) -> void:
    var player = level.player
    if player == null or not is_instance_valid(player) or camera == null:
        return
    var target := to3(player.global_position, 0.9)
    var eye := camera.global_position
    for wall in _blockers:
        var mesh: MeshInstance3D = wall
        var box: AABB = mesh.global_transform * mesh.get_aabb()
        # Does the line from the camera to the player's chest pass through this wall (with some margin)?
        var hides: bool = box.grow(0.35).intersects_segment(eye, target) != null
        var material := mesh.material_override as StandardMaterial3D
        if material == null:
            continue
        var alpha := material.albedo_color.a
        var goal := 0.22 if hides else 1.0
        alpha = move_toward(alpha, goal, delta * 4.0)
        if alpha < 0.999:
            material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA_DEPTH_PRE_PASS
        else:
            material.transparency = BaseMaterial3D.TRANSPARENCY_DISABLED
        material.albedo_color.a = alpha


## A ring on the ground where the player aims, and a faint line to it; red over an animal or enemy.
func _build_reticle() -> void:
    var paint := StandardMaterial3D.new()
    paint.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
    paint.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
    paint.albedo_color = Color(1, 1, 1, 0.85)
    paint.no_depth_test = true
    _reticle = Node3D.new()
    var ring := MeshInstance3D.new()
    var torus := TorusMesh.new()
    torus.inner_radius = 0.42
    torus.outer_radius = 0.5
    ring.mesh = torus
    ring.material_override = paint
    _reticle.add_child(ring)
    for i in 4:
        var tick := MeshInstance3D.new()
        tick.mesh = _box_mesh(Vector3(0.05, 0.02, 0.22))
        tick.material_override = paint
        tick.position = Vector3(sin(i * PI / 2.0), 0, cos(i * PI / 2.0)) * 0.62
        tick.rotation.y = i * PI / 2.0
        _reticle.add_child(tick)
    add_child(_reticle)
    _aim_line = MeshInstance3D.new()
    _aim_line.mesh = _box_mesh(Vector3(0.035, 0.01, 1.0))
    var faint: StandardMaterial3D = paint.duplicate()
    faint.albedo_color = Color(1, 1, 1, 0.28)
    _aim_line.material_override = faint
    add_child(_aim_line)


func _update_reticle(delta: float) -> void:
    if _reticle == null:
        return
    var player = level.player
    var alive: bool = player != null and is_instance_valid(player) and player.get("aim_target") != null
    var from := to3(player.global_position) if alive else Vector3.ZERO
    var target := to3(player.get("aim_target")) if alive else Vector3.ZERO
    var show := alive and from.distance_to(target) > s * 1.2
    _reticle.visible = show
    _aim_line.visible = show
    if not show:
        return
    var on_target := false
    for enemy in get_tree().get_nodes_in_group("enemies"):
        if is_instance_valid(enemy) and (enemy as Node2D).global_position.distance_to(player.get("aim_target")) < GameState.TILE * 0.9:
            on_target = true
    var paint := (_reticle.get_child(0) as MeshInstance3D).material_override as StandardMaterial3D
    paint.albedo_color = Color(1.0, 0.3, 0.22, 0.95) if on_target else Color(1, 1, 1, 0.85)
    _reticle.position = target + Vector3(0, 0.06, 0)
    _reticle.rotation.y += delta * (2.5 if on_target else 0.8)
    _reticle.scale = Vector3.ONE * (0.85 + 0.12 * sin(_time * 8.0) if on_target else 1.0)
    var start := from + (target - from).normalized() * 0.7
    var finish := target - (target - from).normalized() * 0.6
    _aim_line.position = (start + finish) / 2.0 + Vector3(0, 0.05, 0)
    _aim_line.scale = Vector3(1, 1, maxf(0.01, start.distance_to(finish)))
    _aim_line.look_at(finish + Vector3(0, 0.05, 0), Vector3.UP)


func _snap_camera() -> void:
    var player = level.player
    var focus := to3(player.global_position) if player != null and is_instance_valid(player) else Vector3.ZERO
    camera.position = focus + _offset
    camera.look_at(focus + Vector3(0, 0.8, 0), Vector3.UP)


func _follow_camera(delta: float) -> void:
    var player = level.player
    if player == null or not is_instance_valid(player):
        return
    var focus := to3(player.global_position)
    # Lead the camera a little towards where the player aims.
    var aim: Vector2 = player.get("facing") if player.get("facing") != null else Vector2.ZERO
    if _ranged and is_physics_processing() and not GameState.playtest:
        # Playing with the mouse: look ahead by where the cursor sits on screen (not where it hits the
        # ground, which moves with the camera and would make it drift after the cursor).
        var size := get_viewport().get_visible_rect().size
        var off := (get_viewport().get_mouse_position() - size / 2.0) / size.y
        var right := Vector3(camera.global_basis.x.x, 0.0, camera.global_basis.x.z).normalized()
        var ahead := Vector3(-camera.global_basis.z.x, 0.0, -camera.global_basis.z.z).normalized()
        focus += (right * off.x - ahead * off.y) * 7.0
    elif _ranged and player.get("aim_target") != null:
        var reach: Vector3 = to3(player.get("aim_target")) - focus
        focus += reach.limit_length(16.0) * 0.5
    else:
        focus += Vector3(aim.x, 0, aim.y) * _lead
    _shake = maxf(0.0, _shake - delta * 1.6)
    var shake: float = (float(player.get("_shake")) if player.get("_shake") != null else 0.0) + _shake
    var wobble := Vector3(randf_range(-1, 1), 0, randf_range(-1, 1)) * shake * 0.25
    camera.position = camera.position.lerp(focus + _offset, minf(1.0, delta * _follow)) + wobble
    camera.look_at(camera.position - _offset + Vector3(0, 0.8, 0), Vector3.UP)
