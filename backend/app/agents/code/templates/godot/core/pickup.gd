extends Area2D
## An item or resource the player collects by walking over it.

const Look = preload("res://core/look.gd")

var item := ""
var _sprite: Sprite2D = null
var _time := 0.0


func _ready() -> void:
    z_index = 4
    add_to_group("pickups")
    set_meta("guide_label", "Pick up " + item.replace("_", " "))
    var shape := CollisionShape2D.new()
    var circle := CircleShape2D.new()
    circle.radius = GameState.TILE * 0.4
    shape.shape = circle
    add_child(shape)
    _sprite = Look.make_sprite(self, "item_" + item, 0.85)
    _time = randf() * TAU
    body_entered.connect(_on_body_entered)


func _process(delta: float) -> void:
    _time += delta
    if _sprite != null:
        _sprite.position.y = -3.0 - sin(_time * 3.0) * 2.0
    queue_redraw()


func _on_body_entered(body: Node) -> void:
    if body.is_in_group("player"):
        GameState.burst(global_position, Color(1.0, 0.85, 0.35), 10)
        GameState.add_item(item, 1)
        queue_free()


func _draw() -> void:
    var r := GameState.TILE * 0.22
    Look.shadow(self, r * 1.4)
    if _sprite != null:
        return
    var lift := -sin(_time * 3.0) * 2.0
    var points := PackedVector2Array([Vector2(0, -r + lift), Vector2(r, lift), Vector2(0, r + lift), Vector2(-r, lift)])
    draw_colored_polygon(points, Color(0.95, 0.68, 0.25))
