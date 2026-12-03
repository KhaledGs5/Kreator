extends Node
## Global game state (autoload "GameState"): world data, inventory, objectives and level flow.

signal stats_changed(health: float, max_health: float, stamina: float, max_stamina: float)
signal inventory_changed
signal objectives_changed
signal message_posted(text: String)
signal game_ended(title: String, text: String)
signal item_added(item: String, amount: int)
signal enemy_died(enemy_id: String)
## Something a character did, for the 3D stage to animate: "attack", "shoot", "hit" or "die".
signal actor_event(actor: Node, kind: String)

const TILE := 32
const ART_SCALE := 2.0  # art is drawn on a 64-unit canvas and rasterized at 2x for the zoomed camera
const WORLD_PATH := "res://data/world.json"
const ART_PATH := "res://data/art.json"
const LEVEL_SCENE := "res://scenes/level.tscn"
const MENU_SCENE := "res://scenes/main_menu.tscn"
const END_SCENE := "res://scenes/end_screen.tscn"
const Pickup = preload("res://core/pickup.gd")

var world: Dictionary = {}
var level_index := 0
var inventory: Dictionary = {}
var objectives: Array = []  # Array of {"text": String, "done": bool}
var is_night := false
var rules = null  # the current level's game/rules.gd node
var level = null  # the current level node
var end_title := ""
var end_message := ""
var smoke_test := false
var playtest := false  # a bot plays every level and reports what happened
var showcase := false  # with --playtest: show the full look (3D stage, atmosphere, guide) while the bot plays, for trailers
var clock := 0.0  # game time in seconds; use it for cooldowns so they follow the simulation
var art: Dictionary = {}  # data/art.json: lighting, palette and props per zone type
var screenshot_dir := ""  # set by --screenshots=<dir>: capture every level, then quit
var _textures: Dictionary = {}
var stage_data: Dictionary = {}  # data/stage.json: the 2.5D view's models (empty for the 2D look)
var stage = null  # the current level's 3D stage, when there is one


func _ready() -> void:
    var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(WORLD_PATH))
    if parsed is Dictionary:
        world = parsed
    else:
        push_error("Could not read " + WORLD_PATH)
    if FileAccess.file_exists(ART_PATH):
        var art_data: Variant = JSON.parse_string(FileAccess.get_file_as_string(ART_PATH))
        if art_data is Dictionary:
            art = art_data
    if FileAccess.file_exists("res://data/stage.json"):
        var stage_json: Variant = JSON.parse_string(FileAccess.get_file_as_string("res://data/stage.json"))
        if stage_json is Dictionary:
            stage_data = stage_json
    smoke_test = "--smoke-test" in OS.get_cmdline_user_args()
    playtest = "--playtest" in OS.get_cmdline_user_args()
    showcase = playtest and "--showcase" in OS.get_cmdline_user_args()
    for arg in OS.get_cmdline_user_args():
        if arg.begins_with("--screenshots="):
            screenshot_dir = arg.trim_prefix("--screenshots=")
    if smoke_test or playtest or screenshot_dir != "":
        # A broken project must not hang a test run: quit after a generous limit.
        var limit := 700.0 if playtest else 90.0
        get_tree().create_timer(limit, true, true).timeout.connect(_watchdog)
        # Same seed every run, so test results are repeatable and before/after comparisons are fair.
        seed(20261126)
    _register_inputs()


func _watchdog() -> void:
    printerr("ERROR: Test run stopped by the watchdog (the game never finished its run).")
    get_tree().quit(1)


func _physics_process(delta: float) -> void:
    clock += delta


func _register_inputs() -> void:
    for binding in world.get("input", []):
        var action: String = str(binding.get("action", ""))
        if action == "":
            continue
        if not InputMap.has_action(action):
            InputMap.add_action(action)
        for control in binding.get("events", []):
            var event: InputEvent = _make_event(control)
            if event != null:
                InputMap.action_add_event(action, event)


func _make_event(control: Dictionary) -> InputEvent:
    if str(control.get("type", "")) == "mouse":
        var mouse := InputEventMouseButton.new()
        mouse.button_index = int(control.get("button", 1)) as MouseButton
        return mouse
    var keycode := OS.find_keycode_from_string(str(control.get("key", "")))
    if keycode == KEY_NONE:
        return null
    var key := InputEventKey.new()
    key.physical_keycode = keycode
    return key


# ---------- Level flow ----------

func levels() -> Array:
    return world.get("levels", [])


func current_level() -> Dictionary:
    var all := levels()
    if all.is_empty():
        return {}
    return all[clampi(level_index, 0, all.size() - 1)]


func start_game() -> void:
    level_index = 0
    inventory.clear()
    for item in world.get("starting_inventory", []):
        inventory[str(item)] = item_count(str(item)) + 1
    inventory_changed.emit()
    is_night = false
    _load_level()


func next_level() -> void:
    if level_index + 1 >= levels().size():
        win("You made it through every level.")
    else:
        level_index += 1
        _load_level()


func go_to_level(target: String) -> void:
    if playtest:
        # Play-tests visit every level once, in order.
        playtest_next()
        return
    if target == "" or target == "end":
        next_level()
        return
    var all := levels()
    for i in all.size():
        if str(all[i].get("id", "")) == target:
            level_index = i
            _load_level()
            return
    push_warning("Unknown level: " + target)
    next_level()


func try_exit(target: String) -> void:
    if rules != null and not rules.can_exit(target):
        return
    go_to_level(target)


func _load_level() -> void:
    objectives.clear()
    get_tree().call_deferred("change_scene_to_file", LEVEL_SCENE)


func win(text: String = "You win!") -> void:
    _end("Victory", text)


func lose(text: String = "Game over") -> void:
    _end("Game over", text)


func _end(title: String, text: String) -> void:
    if smoke_test:
        print("SMOKE_END %s: %s" % [title, text])
        return
    if playtest:
        game_ended.emit(title, text)
        return
    end_title = title
    end_message = text
    get_tree().call_deferred("change_scene_to_file", END_SCENE)


func smoke_next() -> void:
    if level_index + 1 < levels().size():
        level_index += 1
        _load_level()
    else:
        print("SMOKE_TEST_DONE levels=%d" % levels().size())
        get_tree().quit(0)


## Screenshot mode: move on to the next level, or quit after the last one.
func screenshot_next() -> void:
    if level_index + 1 < levels().size():
        level_index += 1
        _load_level()
    else:
        print("SHOTS_DONE")
        get_tree().quit(0)


## Play-test: move on to the next level even if the bot couldn't leave this one.
func playtest_next() -> void:
    if level_index + 1 < levels().size():
        level_index += 1
        _load_level()
    else:
        print("PLAYTEST_DONE")
        get_tree().quit(0)


# ---------- Inventory ----------

var _quantity := RegEx.create_from_string(r"\(?\s*(?<![a-z0-9])(x\s*\d+|\d+\s*x)\s*\)?(?![a-z])")
var _not_word := RegEx.create_from_string("[^a-z0-9]+")


## One spelling per item, as the game data uses: "Arrows (x10)", "arrows" and "Arrows" are the same item.
func item_key(item: String) -> String:
    var key := _not_word.sub(_quantity.sub(item.to_lower(), " ", true), "_", true).strip_edges()
    while key.begins_with("_"):
        key = key.substr(1)
    while key.ends_with("_"):
        key = key.left(-1)
    return key if key != "" else item


func item_count(item: String) -> int:
    return int(inventory.get(item_key(item), 0))


func add_item(item: String, amount: int = 1) -> void:
    item = item_key(item)
    inventory[item] = item_count(item) + amount
    inventory_changed.emit()
    item_added.emit(item, amount)
    say("+%d %s" % [amount, item.replace("_", " ")])
    if rules != null:
        rules.on_item_collected(item, amount)


func use_item(item: String, amount: int = 1) -> bool:
    item = item_key(item)
    var count := item_count(item)
    if count < amount:
        return false
    if count == amount:
        inventory.erase(item)
    else:
        inventory[item] = count - amount
    inventory_changed.emit()
    return true


# ---------- Objectives and messages ----------

func say(text: String) -> void:
    message_posted.emit(text)


func set_objectives(texts: Array) -> void:
    objectives = []
    for text in texts:
        objectives.append({"text": str(text), "done": false})
    objectives_changed.emit()


func complete_objective(text: String) -> void:
    var needle := text.to_lower().replace("_", " ")
    for objective in objectives:
        var name: String = str(objective["text"]).to_lower()
        if not objective["done"] and (name == needle or needle in name or name in needle):
            objective["done"] = true
            objectives_changed.emit()
            say("Objective complete: " + str(objective["text"]))
            return


func all_objectives_done() -> bool:
    for objective in objectives:
        if not objective["done"]:
            return false
    return true


# ---------- Events from the level, forwarded to the rules ----------

func objective_reached(objective: String) -> void:
    # A marker named like an objective completes it; the rules can do more in their hook.
    complete_objective(objective)
    if rules != null:
        rules.on_objective_reached(objective)


func zone_entered(zone_id: String, zone_type: String) -> void:
    if rules != null:
        rules.on_zone_entered(zone_id, zone_type)


func enemy_killed(enemy_id: String) -> void:
    enemy_died.emit(enemy_id)
    if rules != null:
        rules.on_enemy_killed(enemy_id)


func npc_talked(npc_id: String) -> void:
    if rules != null:
        rules.on_npc_talked(npc_id)


func report_player(player) -> void:
    stats_changed.emit(player.health, player.max_health, player.stamina, player.max_stamina)


# ---------- Art and effects ----------

## The texture for an art asset (e.g. "player", "enemy_walker", "tile_street"), or null if there is none.
func texture(id: String) -> Texture2D:
    if _textures.has(id):
        return _textures[id]
    var result: Texture2D = null
    var image := Image.new()
    var painted := "res://art/%s.webp.b64" % id  # painted art: WebP stored as base64 text
    var drawn := "res://art/%s.svg" % id
    if FileAccess.file_exists(painted):
        if image.load_webp_from_buffer(Marshalls.base64_to_raw(FileAccess.get_file_as_string(painted))) == OK:
            image.generate_mipmaps()
            result = ImageTexture.create_from_image(image)
    elif FileAccess.file_exists(drawn):
        if image.load_svg_from_string(FileAccess.get_file_as_string(drawn), ART_SCALE) == OK:
            result = ImageTexture.create_from_image(image)
    _textures[id] = result
    return result


## The texture for `id` with its normal map, when it has one, so 2D lights shade it as if it had depth.
func lit_texture(id: String) -> Texture2D:
    var key := id + "#lit"
    if _textures.has(key):
        return _textures[key]
    var result: Texture2D = texture(id)
    var path := "res://art/%s.normal.webp.b64" % id
    if result != null and FileAccess.file_exists(path):
        var image := Image.new()
        if image.load_webp_from_buffer(Marshalls.base64_to_raw(FileAccess.get_file_as_string(path))) == OK:
            image.generate_mipmaps()
            var lit := CanvasTexture.new()
            lit.diffuse_texture = result
            lit.normal_texture = ImageTexture.create_from_image(image)
            lit.texture_filter = CanvasItem.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS
            lit.texture_repeat = CanvasItem.TEXTURE_REPEAT_ENABLED
            result = lit
    _textures[key] = result
    return result


## Where a point of the 2D world shows on screen (through the 3D camera in the 2.5D view).
func screen_position(point: Vector2) -> Vector2:
    if stage != null and is_instance_valid(stage):
        return stage.screen_position(point)
    return get_viewport().get_canvas_transform() * point


## The key bound to an input action, as players see it (e.g. "E"), or the action's name.
func key_label(action: String) -> String:
    if InputMap.has_action(action):
        for event in InputMap.action_get_events(action):
            if event is InputEventKey:
                var code: int = event.physical_keycode if event.physical_keycode != 0 else event.keycode
                return OS.get_keycode_string(code)
            if event is InputEventMouseButton:
                return "Left click" if event.button_index == MOUSE_BUTTON_LEFT else "Right click"
    return action.replace("_", " ")


## The atmosphere of level `level_id` from data/art.json, with calm defaults.
func atmosphere(level_id: String) -> Dictionary:
    var mood: Dictionary = {"weather": "clear", "fog": 0.12, "tint": "", "vignette": 0.35, "sun": 0.5}
    mood.merge(art.get("atmosphere", {}).get(level_id, {}), true)
    return mood


## How many world tiles one repeat of tile art `id` covers per side (painted tiles are bigger).
func tile_span(id: String) -> float:
    return float(art.get("tile_spans", {}).get(id, 2))


## An art colour from data/art.json (e.g. "night_light"), or the fallback.
func art_color(key: String, fallback: Color) -> Color:
    var value := str(art.get("lighting", {}).get(key, ""))
    return Color.html(value) if Color.html_is_valid(value) else fallback


## A quick burst of particles (hits, deaths, pickups).
func burst(at: Vector2, color: Color, amount: int = 10) -> void:
    if level == null or smoke_test or playtest:
        return
    var particles := CPUParticles2D.new()
    particles.position = at
    particles.one_shot = true
    particles.amount = amount
    particles.lifetime = 0.45
    particles.explosiveness = 1.0
    particles.spread = 180.0
    particles.gravity = Vector2.ZERO
    particles.initial_velocity_min = 40.0
    particles.initial_velocity_max = 120.0
    particles.damping_min = 80.0
    particles.damping_max = 120.0
    particles.scale_amount_min = 2.0
    particles.scale_amount_max = 4.0
    particles.color = color
    particles.z_index = 20
    level.add_child(particles)
    particles.emitting = true
    particles.finished.connect(particles.queue_free)


# ---------- Spawning ----------

## Create a node from a script, falling back to `fallback` if the script is missing or broken.
func instantiate(path: String, fallback: String = ""):
    var script = load(path) if ResourceLoader.exists(path) else null
    if script == null or not script.can_instantiate():
        push_error("Could not use script " + path)
        if fallback == "":
            return null
        script = load(fallback)
    return script.new()


func spawn_enemy(enemy_id: String, at: Vector2):
    var path := "res://game/enemies/%s.gd" % enemy_id
    if level == null or not ResourceLoader.exists(path):
        push_warning("No enemy script for " + enemy_id)
        return null
    var enemy = instantiate(path, "res://core/enemy_base.gd")
    enemy.enemy_id = enemy_id
    enemy.position = at
    level.add_child(enemy)
    return enemy


func spawn_pickup(item: String, at: Vector2) -> void:
    if level == null:
        return
    var pickup = Pickup.new()
    pickup.item = item_key(item)
    pickup.position = at
    level.call_deferred("add_child", pickup)
