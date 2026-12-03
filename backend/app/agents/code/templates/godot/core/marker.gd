extends Node2D
## A labelled map marker (objectives, exits) that pulses and glows at night.

const Look = preload("res://core/look.gd")

var text := ""
var color := Color.WHITE
var diamond := false
var _time := 0.0
var _light: PointLight2D


func _ready() -> void:
    z_index = 5
    add_to_group("markers")
    var label := Label.new()
    label.text = text
    label.position = Vector2(-50, -36)
    label.size = Vector2(100, 20)
    label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    label.add_theme_font_size_override("font_size", 10)
    label.add_theme_color_override("font_shadow_color", Color(0, 0, 0, 0.9))
    add_child(label)
    _light = Look.make_light(self, 2.0, color)


func _process(delta: float) -> void:
    _time += delta
    _light.energy = (0.8 if GameState.is_night else 0.0) + sin(_time * 3.0) * 0.1
    queue_redraw()


func _draw() -> void:
    var r := GameState.TILE * 0.35
    var pulse := 1.0 + sin(_time * 3.0) * 0.12
    draw_arc(Vector2.ZERO, r * 1.6 * pulse, 0.0, TAU, 40, Color(color, 0.35), 2.0)
    if diamond:
        draw_colored_polygon(PackedVector2Array([Vector2(0, -r), Vector2(r, 0), Vector2(0, r), Vector2(-r, 0)]), color)
        draw_polyline(PackedVector2Array([Vector2(0, -r), Vector2(r, 0), Vector2(0, r), Vector2(-r, 0), Vector2(0, -r)]), Color(0, 0, 0, 0.6), 1.5)
    else:
        draw_rect(Rect2(-r, -r, r * 2.0, r * 2.0), Color(color, 0.25))
        draw_rect(Rect2(-r, -r, r * 2.0, r * 2.0), color, false, 2.5)
