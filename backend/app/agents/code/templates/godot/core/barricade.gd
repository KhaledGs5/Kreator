extends StaticBody2D
## A block the player builds. Enemies that bump into it damage it.

var max_health := 60.0
var health := 60.0


func _ready() -> void:
    add_to_group("barricades")
    health = max_health
    var shape := CollisionShape2D.new()
    var box := RectangleShape2D.new()
    box.size = Vector2.ONE * GameState.TILE * 0.9
    shape.shape = box
    add_child(shape)


func take_damage(amount: float) -> void:
    health -= amount
    queue_redraw()
    if health <= 0.0:
        queue_free()


func _draw() -> void:
    var half := GameState.TILE * 0.45
    var shade := 0.35 + 0.4 * clampf(health / max_health, 0.0, 1.0)
    draw_rect(Rect2(-half, -half, half * 2.0, half * 2.0), Color(shade, shade * 0.75, shade * 0.45))
