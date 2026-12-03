extends CanvasLayer
## On-screen health and stamina bars, objectives, inventory and messages.

const PANEL := Color(0.05, 0.06, 0.08, 0.62)

var _health_fill: ColorRect
var _health_text: Label
var _stamina_fill: ColorRect
var _night: Label
var _inventory: Label
var _objectives: Label
var _objective_panel: PanelContainer
var _message: Label
var _message_panel: PanelContainer
var _message_time := 0.0


func _ready() -> void:
    layer = 10  # above the atmosphere (fog, weather)
    var stats := _panel(Vector2(16, 14))
    var column := VBoxContainer.new()
    column.add_theme_constant_override("separation", 6)
    stats.add_child(column)
    var health := _bar(column, Vector2(220, 16), Color(0.86, 0.22, 0.24))
    _health_fill = health[0]
    _health_text = health[1]
    _stamina_fill = _bar(column, Vector2(220, 8), Color(0.98, 0.78, 0.25))[0]
    _night = _label(13)
    _night.text = "Night"
    _night.modulate = Color(0.65, 0.75, 1.0)
    _night.visible = false
    column.add_child(_night)

    _objective_panel = _panel(Vector2(16, 86))
    _objectives = _label(13)
    _objective_panel.add_child(_objectives)

    var inventory_panel := _panel(Vector2(0, 14))
    inventory_panel.anchor_left = 1.0
    inventory_panel.anchor_right = 1.0
    inventory_panel.offset_left = -236
    inventory_panel.offset_right = -16
    _inventory = _label(13)
    _inventory.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
    inventory_panel.add_child(_inventory)

    _message_panel = _panel(Vector2.ZERO)
    _message_panel.anchor_left = 0.5
    _message_panel.anchor_right = 0.5
    _message_panel.anchor_top = 1.0
    _message_panel.anchor_bottom = 1.0
    _message_panel.grow_horizontal = Control.GROW_DIRECTION_BOTH
    _message_panel.grow_vertical = Control.GROW_DIRECTION_BEGIN
    _message_panel.offset_bottom = -28
    _message = _label(16)
    _message.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    _message_panel.add_child(_message)
    _message_panel.modulate.a = 0.0

    GameState.stats_changed.connect(_on_stats)
    GameState.inventory_changed.connect(_refresh_inventory)
    GameState.objectives_changed.connect(_refresh_objectives)
    GameState.message_posted.connect(_on_message)
    _refresh_inventory()
    _refresh_objectives()


func _panel(at: Vector2) -> PanelContainer:
    var panel := PanelContainer.new()
    var style := StyleBoxFlat.new()
    style.bg_color = PANEL
    style.set_corner_radius_all(8)
    style.content_margin_left = 12
    style.content_margin_right = 12
    style.content_margin_top = 8
    style.content_margin_bottom = 8
    panel.add_theme_stylebox_override("panel", style)
    panel.position = at
    add_child(panel)
    return panel


func _label(font_size: int) -> Label:
    var label := Label.new()
    label.add_theme_font_size_override("font_size", font_size)
    label.add_theme_color_override("font_shadow_color", Color(0, 0, 0, 0.8))
    label.add_theme_constant_override("shadow_offset_x", 1)
    label.add_theme_constant_override("shadow_offset_y", 1)
    return label


## A bar: [fill ColorRect, text Label].
func _bar(parent: Control, size: Vector2, color: Color) -> Array:
    var back := ColorRect.new()
    back.custom_minimum_size = size
    back.color = Color(0, 0, 0, 0.55)
    parent.add_child(back)
    var fill := ColorRect.new()
    fill.size = size
    fill.color = color
    back.add_child(fill)
    var text := _label(11)
    text.size = size
    text.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    text.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
    back.add_child(text)
    return [fill, text]


func _on_stats(health: float, max_health: float, stamina: float, max_stamina: float) -> void:
    var back: Control = _health_fill.get_parent()
    var width: float = back.custom_minimum_size.x
    _health_fill.size.x = width * clampf(health / maxf(max_health, 1.0), 0.0, 1.0)
    _health_text.text = "%d / %d" % [int(health), int(max_health)]
    _stamina_fill.size.x = width * clampf(stamina / maxf(max_stamina, 1.0), 0.0, 1.0)
    _night.visible = GameState.is_night


func _refresh_inventory() -> void:
    var lines: Array = []
    for item in GameState.inventory.keys():
        lines.append("%s  x%d" % [str(item).replace("_", " ").capitalize(), GameState.item_count(item)])
    _inventory.text = "\n".join(lines) if not lines.is_empty() else "Inventory empty"


func _refresh_objectives() -> void:
    var lines: Array = []
    for objective in GameState.objectives:
        lines.append(("[x] " if objective["done"] else "[ ] ") + str(objective["text"]))
    _objectives.text = "\n".join(lines)
    _objective_panel.visible = not lines.is_empty()


func _on_message(text: String) -> void:
    _message.text = text
    _message_time = 4.0


func _process(delta: float) -> void:
    if _message_time > 0.0:
        _message_time -= delta
    _message_panel.modulate.a = clampf(_message_time, 0.0, 1.0)
