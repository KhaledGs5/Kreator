extends Control
## Victory / game over screen.


func _ready() -> void:
    var background := ColorRect.new()
    background.color = Color(0.06, 0.06, 0.08)
    background.set_anchors_preset(Control.PRESET_FULL_RECT)
    add_child(background)

    var box := VBoxContainer.new()
    box.set_anchors_preset(Control.PRESET_CENTER)
    box.add_theme_constant_override("separation", 14)
    box.custom_minimum_size = Vector2(420, 0)
    box.position = Vector2(-210, -90)
    add_child(box)

    var title := Label.new()
    title.text = GameState.end_title
    title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    title.add_theme_font_size_override("font_size", 40)
    box.add_child(title)

    var message := Label.new()
    message.text = GameState.end_message
    message.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    message.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    box.add_child(message)

    var again := Button.new()
    again.text = "Play again"
    again.custom_minimum_size = Vector2(0, 44)
    again.pressed.connect(GameState.start_game)
    box.add_child(again)

    var menu := Button.new()
    menu.text = "Main menu"
    menu.pressed.connect(func(): get_tree().change_scene_to_file(GameState.MENU_SCENE))
    box.add_child(menu)
    again.grab_focus()
