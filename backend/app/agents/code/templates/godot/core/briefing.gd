extends CanvasLayer
## The level briefing: where you are, what to do and how to play. Shown when a level starts (the game
## waits until the player is ready) and again whenever F1 is pressed.

var level: Dictionary = {}
var _goals: VBoxContainer


func _ready() -> void:
    layer = 20
    process_mode = Node.PROCESS_MODE_ALWAYS
    _build()
    _open()


func _build() -> void:
    var dim := ColorRect.new()
    dim.color = Color(0, 0, 0, 0.6)
    dim.set_anchors_preset(Control.PRESET_FULL_RECT)
    add_child(dim)
    var center := CenterContainer.new()
    center.set_anchors_preset(Control.PRESET_FULL_RECT)
    add_child(center)
    var panel := PanelContainer.new()
    panel.custom_minimum_size = Vector2(600, 0)
    var style := StyleBoxFlat.new()
    style.bg_color = Color(0.07, 0.07, 0.09, 0.95)
    style.border_color = Color(1.0, 0.78, 0.3, 0.8)
    style.border_width_left = 4
    style.set_corner_radius_all(8)
    style.set_content_margin_all(24)
    panel.add_theme_stylebox_override("panel", style)
    center.add_child(panel)
    var column := VBoxContainer.new()
    column.add_theme_constant_override("separation", 10)
    panel.add_child(column)

    var title := _text(str(level.get("name", "")), 26, Color.WHITE)
    column.add_child(title)
    var summary := str(level.get("layout", {}).get("summary", ""))
    if summary != "":
        column.add_child(_text(summary, 15, Color(0.85, 0.85, 0.88), true))

    column.add_child(_text("YOUR GOALS", 12, Color(1.0, 0.78, 0.3)))
    _goals = VBoxContainer.new()
    _goals.add_theme_constant_override("separation", 4)
    column.add_child(_goals)

    var help := str(GameState.world.get("controls_help", ""))
    if help != "":
        column.add_child(_text("CONTROLS", 12, Color(1.0, 0.78, 0.3)))
        var grid := GridContainer.new()
        grid.columns = 2
        grid.add_theme_constant_override("h_separation", 24)
        grid.add_theme_constant_override("v_separation", 2)
        for part in help.split("   ", false):
            grid.add_child(_text(part.strip_edges(), 14, Color(0.9, 0.9, 0.92)))
        column.add_child(grid)

    column.add_child(_text(
        "Follow the yellow arrow to your next goal. Walk over items to pick them up.", 13, Color(0.7, 0.7, 0.75), true
    ))
    column.add_child(_text("Press Enter, Space or click to play  ·  F1 shows this again", 13, Color(1.0, 0.78, 0.3)))


func _text(value: String, font_size: int, color: Color, wrap: bool = false) -> Label:
    var label := Label.new()
    label.text = value
    label.add_theme_font_size_override("font_size", font_size)
    label.add_theme_color_override("font_color", color)
    if wrap:
        label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
        label.custom_minimum_size = Vector2(550, 0)
    return label


func _open() -> void:
    for child in _goals.get_children():
        child.queue_free()
    for objective in GameState.objectives:
        var done: bool = objective["done"]
        var mark := "[x] " if done else "[ ] "
        _goals.add_child(_text(mark + str(objective["text"]), 15, Color(0.6, 0.85, 0.6) if done else Color.WHITE, true))
    visible = true
    get_tree().paused = true


func _close() -> void:
    visible = false
    get_tree().paused = false


func _unhandled_input(event: InputEvent) -> void:
    if visible:
        var key: bool = event is InputEventKey and event.pressed and not event.echo and event.keycode in [KEY_ENTER, KEY_KP_ENTER, KEY_SPACE, KEY_ESCAPE, KEY_F1]
        var click: bool = event is InputEventMouseButton and event.pressed
        if key or click:
            _close()
            get_viewport().set_input_as_handled()
    elif event is InputEventKey and event.pressed and not event.echo and event.keycode == KEY_F1:
        _open()
        get_viewport().set_input_as_handled()


func _exit_tree() -> void:
    if get_tree() != null:
        get_tree().paused = false
