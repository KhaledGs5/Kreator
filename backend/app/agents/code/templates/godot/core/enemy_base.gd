extends CharacterBody2D
## Enemy with a simple state machine. game/enemies/<id>.gd extends this: set stats in
## _setup(), and write one function per AI state named _state_<name>(delta).
## Switch states with change_state("chase"). The first state is `state`.

const Projectile = preload("res://core/projectile.gd")
const Look = preload("res://core/look.gd")

var enemy_id := ""
var max_health := 30.0
var health := 30.0
var move_speed := 1.5  # tiles per second
var damage := 5.0
var attack_range := 1.0  # tiles
var attack_cooldown := 1.0  # seconds
var sight_range := 7.0  # tiles
var size := 0.35  # radius in tiles
var color := Color(0.85, 0.25, 0.3)
var drops: Array = []  # item names dropped on death

var state := "idle"
var state_time := 0.0  # seconds since the current state started

var _attack_ready_at := 0.0
var _home := Vector2.ZERO
var _wander_target := Vector2.ZERO
var _flash := 0.0
var _sprite: Sprite2D = null
var _sprite_scale := Vector2.ONE
var _anim_time := 0.0
var _waypoint := Vector2.ZERO
var _path_for := Vector2.INF
var _path_timer := 0.0


func _ready() -> void:
    add_to_group("enemies")
    _setup()
    health = max_health
    var shape := CollisionShape2D.new()
    var circle := CircleShape2D.new()
    circle.radius = GameState.TILE * size
    shape.shape = circle
    add_child(shape)
    _home = global_position
    _wander_target = global_position
    _sprite = Look.make_character(self, "enemy_" + enemy_id, maxf(1.2, size * 2.0 * 1.7))
    if _sprite != null:
        _sprite_scale = _sprite.scale


## Override: set stats (max_health, move_speed, damage, sight_range, drops...) and the first state.
func _setup() -> void:
    pass


func _physics_process(delta: float) -> void:
    state_time += delta
    var method := "_state_" + state
    if has_method(method):
        call(method, delta)
    elif can_see_player():
        chase_player()
        attack_player()
    else:
        stop()
    _flash = maxf(0.0, _flash - delta)
    _anim_time += delta
    if _sprite != null:
        var moving := velocity.length() > 5.0
        var player = get_player()
        var heading: Vector2 = velocity if moving else (player.global_position - global_position if player != null else Vector2.RIGHT)
        if absf(heading.x) > 0.5:
            _sprite.flip_h = heading.x < 0.0
        Look.animate(_sprite, _sprite_scale, moving, _anim_time, _flash, velocity.length())
    queue_redraw()


func change_state(new_state: String) -> void:
    if new_state != state:
        state = new_state
        state_time = 0.0


# ---------- Senses ----------

func get_player():
    return get_tree().get_first_node_in_group("player")


## Distance to the player in tiles (very large if there is no player).
func distance_to_player() -> float:
    var player = get_player()
    if player == null:
        return 99999.0
    return global_position.distance_to(player.global_position) / GameState.TILE


func can_see_player(range_tiles: float = -1.0) -> bool:
    var limit := sight_range if range_tiles < 0.0 else range_tiles
    return distance_to_player() <= limit


func in_attack_range() -> bool:
    return distance_to_player() <= attack_range + size + 0.4


# ---------- Movement ----------

func move_toward_point(target: Vector2, speed_multiplier: float = 1.0) -> void:
    var offset := target - global_position
    if offset.length() < 2.0:
        stop()
        return
    var goal := target
    var level = GameState.level
    if level != null and level.has_method("next_waypoint") and offset.length() > GameState.TILE * 1.2:
        # Walk around walls and big props: re-plan a few times a second or when the target moves.
        _path_timer -= get_physics_process_delta_time()
        if _path_timer <= 0.0 or _path_for.distance_to(target) > GameState.TILE * 0.5 or global_position.distance_to(_waypoint) < 3.0:
            _waypoint = level.next_waypoint(global_position, target)
            _path_for = target
            _path_timer = 0.25
        goal = _waypoint
    velocity = (goal - global_position).normalized() * move_speed * GameState.TILE * speed_multiplier
    move_and_slide()
    _hit_blocking_barricades()


func chase_player(speed_multiplier: float = 1.0) -> void:
    var player = get_player()
    if player != null:
        move_toward_point(player.global_position, speed_multiplier)


func flee_from_player(speed_multiplier: float = 1.0) -> void:
    var player = get_player()
    if player != null:
        move_toward_point(global_position * 2.0 - player.global_position, speed_multiplier)


## Walk to random spots near where this enemy spawned.
func wander(speed_multiplier: float = 0.5, radius_tiles: float = 4.0) -> void:
    if global_position.distance_to(_wander_target) < 4.0:
        var angle := randf() * TAU
        _wander_target = _home + Vector2(cos(angle), sin(angle)) * randf() * radius_tiles * GameState.TILE
    move_toward_point(_wander_target, speed_multiplier)


func patrol(speed_multiplier: float = 0.5) -> void:
    wander(speed_multiplier, 5.0)


func return_home(speed_multiplier: float = 0.8) -> void:
    move_toward_point(_home, speed_multiplier)


func stop() -> void:
    velocity = Vector2.ZERO


## Jump toward the player, stopping at walls.
func leap_at_player(distance_tiles: float = 3.0) -> void:
    var player = get_player()
    if player != null:
        var direction: Vector2 = (player.global_position - global_position).normalized()
        move_and_collide(direction * distance_tiles * GameState.TILE)


# ---------- Combat ----------

## Damage the player if in range and the attack cooldown is ready. Returns true on a hit.
func attack_player(amount: float = -1.0) -> bool:
    var now := GameState.clock
    if now < _attack_ready_at or not in_attack_range():
        return false
    var player = get_player()
    if player == null:
        return false
    _attack_ready_at = now + attack_cooldown
    Look.lunge(_sprite, player.global_position - global_position)
    GameState.actor_event.emit(self, "attack")
    player.take_damage(damage if amount < 0.0 else amount, global_position)
    return true


## Fire a projectile at the player if the attack cooldown is ready.
func shoot_at_player(amount: float = -1.0, speed_tiles: float = 8.0) -> bool:
    var now := GameState.clock
    var player = get_player()
    if now < _attack_ready_at or player == null:
        return false
    _attack_ready_at = now + attack_cooldown
    var direction: Vector2 = (player.global_position - global_position).normalized()
    Look.lunge(_sprite, direction)
    GameState.actor_event.emit(self, "shoot")
    var bullet = Projectile.new()
    bullet.setup(global_position + direction * GameState.TILE * 0.6, direction, speed_tiles * GameState.TILE, damage if amount < 0.0 else amount, "player")
    bullet.color = Color(1.0, 0.4, 0.3)
    get_parent().add_child(bullet)
    return true


## Spawn other enemies of type `other_id` next to this one.
func summon(other_id: String, count: int = 1) -> void:
    for i in count:
        var offset := Vector2(randf_range(-1.5, 1.5), randf_range(-1.5, 1.5)) * GameState.TILE
        GameState.spawn_enemy(other_id, global_position + offset)


func take_damage(amount: float, from = null) -> void:
    if health <= 0.0:
        return
    health -= amount
    _flash = 0.12
    if from is Vector2:
        Look.knockback(_sprite, self, from)
    if health > 0.0:
        GameState.actor_event.emit(self, "hit")
    GameState.burst(global_position, color.lightened(0.2), 6)
    if health <= 0.0:
        die()


func die() -> void:
    for item in drops:
        GameState.spawn_pickup(str(item), global_position)
    GameState.burst(global_position, color, 18)
    GameState.enemy_killed(enemy_id)
    Look.death(self, _sprite)
    GameState.actor_event.emit(self, "die")
    queue_free()


func _hit_blocking_barricades() -> void:
    for i in get_slide_collision_count():
        var collider = get_slide_collision(i).get_collider()
        if collider != null and collider.is_in_group("barricades"):
            var now := GameState.clock
            if now >= _attack_ready_at:
                _attack_ready_at = now + attack_cooldown
                collider.take_damage(damage)


func _draw() -> void:
    var radius := GameState.TILE * size
    Look.shadow(self, radius * 1.3)
    if _sprite == null:
        draw_circle(Vector2.ZERO, radius, Color.WHITE if _flash > 0.0 else color)
    if health < max_health:
        var width := radius * 2.4
        var ratio := clampf(health / max_health, 0.0, 1.0)
        var y := -radius * 2.0 - 22.0
        draw_rect(Rect2(-width / 2.0, y, width, 4.0), Color(0, 0, 0, 0.6))
        draw_rect(Rect2(-width / 2.0, y, width * ratio, 4.0), Color(0.9, 0.2, 0.2))