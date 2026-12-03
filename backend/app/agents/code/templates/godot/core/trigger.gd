extends Area2D
## Invisible area that reacts when the player walks in (and can hurt them while inside).

var on_enter: Callable
var once := false
var damage_per_second := 0.0
var _player = null
var _fired := false


func setup_rect(rect: Rect2) -> void:
    position = rect.get_center()
    var shape := CollisionShape2D.new()
    var box := RectangleShape2D.new()
    box.size = rect.size
    shape.shape = box
    add_child(shape)


func setup_circle(center: Vector2, radius: float) -> void:
    position = center
    var shape := CollisionShape2D.new()
    var circle := CircleShape2D.new()
    circle.radius = radius
    shape.shape = circle
    add_child(shape)


func _ready() -> void:
    body_entered.connect(_on_body_entered)
    body_exited.connect(_on_body_exited)


func _on_body_entered(body: Node) -> void:
    if not body.is_in_group("player"):
        return
    _player = body
    if once and _fired:
        return
    _fired = true
    if on_enter.is_valid():
        on_enter.call()


func _on_body_exited(body: Node) -> void:
    if body == _player:
        _player = null


func _physics_process(delta: float) -> void:
    if _player != null and damage_per_second > 0.0:
        _player.take_damage(damage_per_second * delta)
