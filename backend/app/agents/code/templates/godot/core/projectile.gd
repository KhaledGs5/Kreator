extends Area2D
## A bullet or thrown object that damages the first target it hits.

var direction := Vector2.RIGHT
var speed := 400.0
var damage := 10.0
var target_group := "enemies"
var color := Color(1.0, 0.9, 0.4)
var lifetime := 2.0
## A thrown item (e.g. a spear) lands where the throw ends, so it can be picked up again.
var drop_item := ""


func _enter_tree() -> void:
    add_to_group("projectiles")


func setup(from: Vector2, toward: Vector2, travel_speed: float, hit_damage: float, group: String) -> void:
    position = from
    direction = toward.normalized()
    speed = travel_speed
    damage = hit_damage
    target_group = group


func _ready() -> void:
    var shape := CollisionShape2D.new()
    var circle := CircleShape2D.new()
    circle.radius = 4.0
    shape.shape = circle
    add_child(shape)
    body_entered.connect(_on_body_entered)


func _physics_process(delta: float) -> void:
    position += direction * speed * delta
    lifetime -= delta
    if lifetime <= 0.0:
        _land()


func _on_body_entered(body: Node) -> void:
    if body.is_in_group(target_group):
        body.take_damage(damage)
        _land()
    elif body is StaticBody2D:
        _land()


func _land() -> void:
    if is_queued_for_deletion():
        return
    if drop_item != "":
        GameState.spawn_pickup(drop_item, global_position - direction * 6.0)
    queue_free()


func _draw() -> void:
    draw_circle(Vector2.ZERO, 4.0, color)
