extends CanvasLayer
## Points the way to the next goal. An arrow at the screen edge (or a bobbing pointer over the target
## when it is on screen) and a "Next" line at the top say what to do and how far it is.
## Order: objective markers, people to talk to, items the objectives mention, enemies when an objective
## asks to defeat them, then the exit once every objective is done.

const KILL_WORDS := ["kill", "defeat", "eliminate", "clear", "destroy", "survive the horde", "fight"]
const ACCENT := Color(1.0, 0.78, 0.3)

var _target: Node2D = null
var _label := ""
var _time := 0.0
var _rethink := 0.0
var _canvas: Control


func _ready() -> void:
    layer = 9
    _canvas = Control.new()
    _canvas.set_anchors_preset(Control.PRESET_FULL_RECT)
    _canvas.mouse_filter = Control.MOUSE_FILTER_IGNORE
    _canvas.draw.connect(_draw_guide)
    add_child(_canvas)


func _process(delta: float) -> void:
    _time += delta
    _rethink -= delta
    if _rethink <= 0.0 or not is_instance_valid(_target):
        _choose()
        _rethink = 0.4
    _canvas.queue_redraw()


func _player():
    var level = GameState.level
    return level.player if level != null and is_instance_valid(level.player) else null


func _pending_objectives() -> Array:
    var texts: Array = []
    for objective in GameState.objectives:
        if not objective["done"]:
            texts.append(str(objective["text"]).to_lower())
    return texts


func _mentioned(item: String, texts: Array) -> bool:
    var name := item.replace("_", " ").to_lower()
    for text in texts:
        if name in text:
            return true
    return false


func _choose() -> void:
    _target = null
    _label = ""
    var player = _player()
    if player == null:
        return
    var pending := _pending_objectives()
    var options: Array = get_tree().get_nodes_in_group("guide_objectives")
    if options.is_empty():
        options = get_tree().get_nodes_in_group("guide_npcs")
    if options.is_empty():
        for pickup in get_tree().get_nodes_in_group("pickups"):
            if _mentioned(str(pickup.item), pending):
                options.append(pickup)
    if options.is_empty() and not pending.is_empty():
        for text in pending:
            for word in KILL_WORDS:
                if word in text:
                    options = get_tree().get_nodes_in_group("enemies")
                    break
    if options.is_empty() and pending.is_empty():
        options = get_tree().get_nodes_in_group("guide_exits")
    var best_distance := INF
    for node in options:
        if not is_instance_valid(node) or not (node is Node2D):
            continue
        var distance: float = node.global_position.distance_to(player.global_position)
        if distance < best_distance:
            best_distance = distance
            _target = node
    if _target != null:
        if _target.is_in_group("enemies"):
            _label = "Defeat the " + str(_target.get("enemy_id")).replace("_", " ")
        else:
            _label = str(_target.get_meta("guide_label", "Go here"))
    elif not pending.is_empty():
        _label = str(pending[0]).capitalize()  # e.g. "survive until dawn": nothing to walk to


func _draw_guide() -> void:
    var font := ThemeDB.fallback_font
    var view := _canvas.get_viewport_rect().size
    var player = _player()
    if _label == "":
        return
    var distance_text := ""
    if _target != null and player != null:
        var meters := int(round(_target.global_position.distance_to(player.global_position) / GameState.TILE * 1.5))
        distance_text = "  ·  %d m" % meters
    # "Next" pill at the top.
    var text := "Next: " + _label + distance_text
    var size := font.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, 15)
    var pill := Rect2(Vector2((view.x - size.x) / 2.0 - 14.0, 12.0), Vector2(size.x + 28.0, 30.0))
    _canvas.draw_rect(pill, Color(0.05, 0.05, 0.07, 0.72))
    _canvas.draw_rect(Rect2(pill.position, Vector2(4.0, pill.size.y)), ACCENT)
    _canvas.draw_string(font, pill.position + Vector2(16.0, 21.0), text, HORIZONTAL_ALIGNMENT_LEFT, -1, 15, Color.WHITE)
    _canvas.draw_string(font, Vector2(view.x - 92.0, view.y - 14.0), "F1  Help", HORIZONTAL_ALIGNMENT_LEFT, -1, 13, Color(1, 1, 1, 0.55))
    if _target == null:
        return
    var screen: Vector2 = GameState.screen_position(_target.global_position)
    var margin := 56.0
    var inner := Rect2(Vector2(margin, margin + 40.0), view - Vector2(margin * 2.0, margin * 2.0 + 40.0))
    if inner.has_point(screen):
        # On screen: a bobbing pointer above the target.
        var tip := screen + Vector2(0, -46.0 - absf(sin(_time * 4.0)) * 8.0)
        _canvas.draw_colored_polygon(PackedVector2Array([tip, tip + Vector2(-11, -16), tip + Vector2(11, -16)]), ACCENT)
        _canvas.draw_polyline(PackedVector2Array([tip, tip + Vector2(-11, -16), tip + Vector2(11, -16), tip]), Color(0, 0, 0, 0.6), 2.0)
        return
    # Off screen: an arrow on the edge, pointing at it.
    var center := view / 2.0
    var direction := (screen - center).normalized()
    var scale_x := (inner.size.x / 2.0) / maxf(absf(direction.x), 0.001)
    var scale_y := (inner.size.y / 2.0) / maxf(absf(direction.y), 0.001)
    var at := center + direction * minf(scale_x, scale_y)
    var pulse := 1.0 + sin(_time * 5.0) * 0.12
    var forward := direction * 18.0 * pulse
    var side := direction.orthogonal() * 11.0 * pulse
    var arrow := PackedVector2Array([at + forward, at - forward * 0.6 + side, at - forward * 0.25, at - forward * 0.6 - side])
    _canvas.draw_circle(at, 24.0, Color(0.05, 0.05, 0.07, 0.6))
    _canvas.draw_colored_polygon(arrow, ACCENT)
