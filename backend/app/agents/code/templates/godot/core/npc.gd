extends Area2D
## A friendly character. Walk up and press the interact key to hear their next line.

const Look = preload("res://core/look.gd")

var npc_id := ""
var display_name := ""
var dialogue: Array = []
var _line := 0
var _player_near := false
var _sprite: Sprite2D = null
var _sprite_scale := Vector2.ONE
var _time := 0.0


func _ready() -> void:
    add_to_group("guide_npcs")
    add_to_group("npcs")
    set_meta("guide_label", "Talk to " + display_name)
    # A solid body so the player doesn't walk through them (the talk area around them stays larger).
    var body := StaticBody2D.new()
    var body_shape := CollisionShape2D.new()
    var body_circle := CircleShape2D.new()
    body_circle.radius = GameState.TILE * 0.3
    body_shape.shape = body_circle
    body.add_child(body_shape)
    add_child(body)
    var shape := CollisionShape2D.new()
    var circle := CircleShape2D.new()
    circle.radius = GameState.TILE * 1.2
    shape.shape = circle
    add_child(shape)
    _sprite = Look.make_character(self, "npc_" + npc_id, 1.5)
    if _sprite != null:
        _sprite_scale = _sprite.scale
    var label := Label.new()
    label.text = display_name
    label.position = Vector2(-50, -62)
    label.size = Vector2(100, 20)
    label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    label.add_theme_font_size_override("font_size", 10)
    label.add_theme_color_override("font_shadow_color", Color(0, 0, 0, 0.9))
    add_child(label)
    body_entered.connect(func(body: Node): _set_near(body, true))
    body_exited.connect(func(body: Node): _set_near(body, false))


func _set_near(body: Node, near: bool) -> void:
    if body.is_in_group("player"):
        _player_near = near
        if near:
            GameState.say("Press %s to talk to %s" % [GameState.key_label("interact"), display_name])


func _process(delta: float) -> void:
    _time += delta
    Look.animate(_sprite, _sprite_scale, false, _time, 0.0)
    if _player_near and InputMap.has_action("interact") and Input.is_action_just_pressed("interact"):
        talk()
    queue_redraw()


func talk() -> void:
    if not dialogue.is_empty():
        GameState.say("%s: %s" % [display_name, str(dialogue[_line % dialogue.size()])])
        _line += 1
    remove_from_group("guide_npcs")
    GameState.npc_talked(npc_id)


func _draw() -> void:
    Look.shadow(self, GameState.TILE * 0.42)
    if _player_near:
        draw_arc(Vector2.ZERO, GameState.TILE * 0.8, 0.0, TAU, 32, Color(0.4, 0.75, 1.0, 0.6), 2.0)
    if _sprite == null:
        draw_circle(Vector2.ZERO, GameState.TILE * 0.33, Color(0.25, 0.6, 1.0))
