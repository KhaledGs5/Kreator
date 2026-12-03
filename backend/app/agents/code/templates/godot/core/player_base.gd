extends CharacterBody2D
## Top-down player. game/player.gd extends this: set stats and add abilities in _setup(),
## and perform them in _use_ability(id) with the helper functions below.

const Projectile = preload("res://core/projectile.gd")
const Barricade = preload("res://core/barricade.gd")
const Look = preload("res://core/look.gd")

# Stats (set in _setup)
var max_health := 100.0
var health := 100.0
var max_stamina := 100.0
var stamina := 100.0
var stamina_regen := 15.0  # per second
var move_speed := 4.0  # tiles per second
var sprint_multiplier := 1.6
var color := Color(0.55, 0.45, 1.0)

var abilities: Dictionary = {}  # id -> {"cooldown": float, "cost": float, "ready_at": float}
var facing := Vector2.RIGHT
var invulnerable := false
var aim_target = null  # Vector2 to aim at instead of the mouse (used by the play-test bot)
var light_on := false
var _flash := 0.0
var _camera: Camera2D
var _sprite: Sprite2D = null
var _sprite_scale := Vector2.ONE
var _light: PointLight2D
var _shake := 0.0
var _anim_time := 0.0
# Jumping: `air` is the height above the ground in tiles (the 2D sprite and the 3D model rise by it).
var air := 0.0
var airborne := false
var _jump_time := 0.0
var _jump_duration := 0.55
var _jump_height := 1.0
var _jump_dodges := true


func _ready() -> void:
    add_to_group("player")
    var shape := CollisionShape2D.new()
    var circle := CircleShape2D.new()
    circle.radius = GameState.TILE * 0.35
    shape.shape = circle
    add_child(shape)
    _camera = Camera2D.new()
    _camera.position_smoothing_enabled = true
    _camera.zoom = Vector2(2, 2)
    add_child(_camera)
    _sprite = Look.make_character(self, "player", 1.5)
    if _sprite != null:
        _sprite_scale = _sprite.scale
    _light = Look.make_light(self, 5.0, GameState.art_color("light_color", Color(1.0, 0.92, 0.75)))
    _light.shadow_enabled = true  # walls block the player's light
    _light.shadow_filter = Light2D.SHADOW_FILTER_PCF5
    _light.shadow_color = Color(0, 0, 0, 0.85)
    _setup()
    health = max_health
    stamina = max_stamina
    GameState.report_player(self)


## Override: set stats and call add_ability() for every ability.
func _setup() -> void:
    pass


## Override: perform the ability with this id (cooldown and stamina are already handled).
func _use_ability(_id: String) -> void:
    pass


func add_ability(id: String, cooldown: float = 0.5, stamina_cost: float = 0.0) -> void:
    abilities[id] = {"cooldown": cooldown, "cost": stamina_cost, "ready_at": 0.0}


func use_ability(id: String) -> bool:
    if not abilities.has(id):
        return false
    var ability: Dictionary = abilities[id]
    var now := GameState.clock
    if now < float(ability["ready_at"]) or stamina < float(ability["cost"]):
        return false
    stamina -= float(ability["cost"])
    ability["ready_at"] = now + float(ability["cooldown"])
    _use_ability(id)
    GameState.report_player(self)
    return true


func set_camera_limits(bounds: Rect2) -> void:
    _camera.limit_left = int(bounds.position.x)
    _camera.limit_top = int(bounds.position.y)
    _camera.limit_right = int(bounds.end.x)
    _camera.limit_bottom = int(bounds.end.y)


func _physics_process(delta: float) -> void:
    var input := Input.get_vector("move_left", "move_right", "move_up", "move_down")
    var speed := move_speed * GameState.TILE
    if Input.is_action_pressed("sprint") and stamina > 0.0 and input != Vector2.ZERO:
        speed *= sprint_multiplier
        stamina = maxf(0.0, stamina - 25.0 * delta)
    else:
        stamina = minf(max_stamina, stamina + stamina_regen * delta)
    velocity = input * speed
    move_and_slide()

    var aim: Vector2 = (aim_target if aim_target != null else get_global_mouse_position()) - global_position
    if aim.length() > 4.0:
        facing = aim.normalized()
    elif input != Vector2.ZERO:
        facing = input.normalized()

    for id in abilities.keys():
        if InputMap.has_action("ability_" + id) and Input.is_action_just_pressed("ability_" + id):
            use_ability(id)

    if airborne:
        _jump_time += delta
        var t := clampf(_jump_time / _jump_duration, 0.0, 1.0)
        air = sin(PI * t) * _jump_height
        if t >= 1.0:
            airborne = false
            air = 0.0
            GameState.actor_event.emit(self, "land")
    _flash = maxf(0.0, _flash - delta)
    _anim_time += delta
    if _sprite != null:
        if absf(facing.x) > 0.2:
            _sprite.flip_h = facing.x < 0.0
        Look.animate(_sprite, _sprite_scale, velocity.length() > 5.0, _anim_time, _flash, velocity.length())
        _sprite.position.y -= air * GameState.TILE
    var glow := (1.1 if GameState.is_night else 0.0) + (0.7 if light_on else 0.0)
    _light.energy = lerpf(_light.energy, glow, minf(1.0, delta * 4.0))
    _shake = maxf(0.0, _shake - delta * 3.0)
    _camera.offset = Vector2(randf_range(-1.0, 1.0), randf_range(-1.0, 1.0)) * _shake * 5.0
    GameState.report_player(self)
    queue_redraw()


# ---------- Helpers for abilities ----------

## Hit every enemy within range in front of the player. Returns how many were hit.
func melee_attack(damage: float, range_tiles: float = 1.5, arc_degrees: float = 120.0) -> int:
    var hits := 0
    for enemy in get_tree().get_nodes_in_group("enemies"):
        var offset: Vector2 = enemy.global_position - global_position
        var in_range := offset.length() <= range_tiles * GameState.TILE
        var in_arc := absf(rad_to_deg(facing.angle_to(offset))) <= arc_degrees / 2.0
        if in_range and in_arc:
            enemy.take_damage(damage, global_position)
            hits += 1
    _flash = 0.15
    Look.lunge(_sprite, facing)
    GameState.actor_event.emit(self, "attack")
    return hits


## Fire a projectile where the player is aiming. Uses one `ammo_item` if given.
func shoot(damage: float, speed_tiles: float = 12.0, ammo_item: String = "") -> bool:
    if ammo_item != "" and not GameState.use_item(ammo_item):
        GameState.say("Out of " + ammo_item.replace("_", " "))
        return false
    var bullet = Projectile.new()
    bullet.setup(global_position + facing * GameState.TILE * 0.6, facing, speed_tiles * GameState.TILE, damage, "enemies")
    bullet.drop_item = ammo_item  # a thrown spear (or arrow) lands and can be picked up again
    get_parent().add_child(bullet)
    Look.knockback(_sprite, self, global_position + facing * GameState.TILE)  # recoil
    GameState.actor_event.emit(self, "shoot")
    return true


## Damage every enemy within a radius around the player.
func area_attack(damage: float, radius_tiles: float = 2.0) -> int:
    var hits := 0
    for enemy in get_tree().get_nodes_in_group("enemies"):
        if enemy.global_position.distance_to(global_position) <= radius_tiles * GameState.TILE:
            enemy.take_damage(damage, global_position)
            hits += 1
    _flash = 0.2
    return hits


## Jump: an arc `height_tiles` high lasting `duration` seconds. While in the air the player keeps moving
## and, with `dodge`, attacks miss. Returns false while already in the air.
func jump(height_tiles: float = 1.0, duration: float = 0.55, dodge: bool = true) -> bool:
    if airborne:
        return false
    airborne = true
    _jump_time = 0.0
    _jump_height = clampf(height_tiles, 0.2, 3.0)
    _jump_duration = clampf(duration, 0.2, 2.0)
    _jump_dodges = dodge
    GameState.actor_event.emit(self, "jump")
    return true


## Quickly move in the facing direction, stopping at walls.
func dash(distance_tiles: float = 3.0) -> void:
    move_and_collide(facing * distance_tiles * GameState.TILE)


## Restore health. Uses one `item` if given.
func heal(amount: float, item: String = "") -> bool:
    if item != "" and not GameState.use_item(item):
        GameState.say("No " + item.replace("_", " "))
        return false
    health = minf(max_health, health + amount)
    return true


## Place a blocking barricade one tile in front. Uses one `item` if given.
func place_block(item: String = "", block_health: float = 60.0) -> bool:
    if item != "" and not GameState.use_item(item):
        GameState.say("Need " + item.replace("_", " "))
        return false
    var block = Barricade.new()
    block.max_health = block_health
    block.position = global_position + facing * GameState.TILE * 1.2
    get_parent().add_child(block)
    return true


func toggle_light() -> void:
    light_on = not light_on
    GameState.say("Light on" if light_on else "Light off")


func take_damage(amount: float, from = null) -> void:
    if invulnerable or health <= 0.0 or (airborne and _jump_dodges):
        return
    health -= amount
    _flash = 0.1
    if from is Vector2:
        Look.knockback(_sprite, self, from)
    GameState.actor_event.emit(self, "hit")
    _shake = minf(1.0, _shake + 0.5)
    GameState.burst(global_position, Color(1.0, 0.3, 0.3), 8)
    if health <= 0.0:
        health = 0.0
        die()


func die() -> void:
    GameState.actor_event.emit(self, "die")
    GameState.lose("You died.")


func _draw() -> void:
    var radius := GameState.TILE * 0.35
    Look.shadow(self, radius * 1.2)
    if _sprite != null:
        return
    # No art: a simple marker.
    if _flash > 0.0:
        draw_circle(Vector2.ZERO, radius * 1.6, Color(1, 1, 1, 0.25))
    draw_circle(Vector2.ZERO, radius, color)
    draw_line(Vector2.ZERO, facing * radius * 1.5, Color.WHITE, 3.0)