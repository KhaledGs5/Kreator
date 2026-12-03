extends Control
## Title screen: the game's own ground art behind the title, with the hero in front.


func _ready() -> void:
    if GameState.smoke_test or GameState.playtest or GameState.screenshot_dir != "":
        GameState.start_game()
        return
    var background := ColorRect.new()
    background.color = Color(0.08, 0.08, 0.1)
    background.set_anchors_preset(Control.PRESET_FULL_RECT)
    add_child(background)

    var ground: Texture2D = GameState.texture("tile_ground")
    if ground != null:
        var tiles := TextureRect.new()
        tiles.texture = ground
        tiles.stretch_mode = TextureRect.STRETCH_TILE
        tiles.set_anchors_preset(Control.PRESET_FULL_RECT)
        tiles.modulate = Color(0.45, 0.45, 0.5)
        add_child(tiles)
        var shade := ColorRect.new()
        shade.color = Color(0, 0, 0, 0.45)
        shade.set_anchors_preset(Control.PRESET_FULL_RECT)
        add_child(shade)

    var hero: Texture2D = GameState.texture("player")
    if hero != null:
        var portrait := TextureRect.new()
        portrait.texture = hero
        portrait.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
        portrait.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
        portrait.custom_minimum_size = Vector2(160, 160)
        portrait.set_anchors_preset(Control.PRESET_CENTER_TOP)
        portrait.position = Vector2(-80, 40)
        portrait.size = Vector2(160, 160)
        add_child(portrait)

    var box := VBoxContainer.new()
    box.set_anchors_preset(Control.PRESET_CENTER)
    box.alignment = BoxContainer.ALIGNMENT_CENTER
    box.add_theme_constant_override("separation", 14)
    box.custom_minimum_size = Vector2(520, 0)
    box.position = Vector2(-260, -60)
    add_child(box)

    var title := Label.new()
    title.text = str(GameState.world.get("title", "Game"))
    title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    title.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    title.add_theme_font_size_override("font_size", 46)
    title.add_theme_color_override("font_shadow_color", Color(0, 0, 0, 0.9))
    title.add_theme_constant_override("shadow_offset_x", 2)
    title.add_theme_constant_override("shadow_offset_y", 3)
    box.add_child(title)

    var tagline := Label.new()
    tagline.text = str(GameState.world.get("tagline", ""))
    tagline.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    tagline.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    tagline.modulate = Color(1, 1, 1, 0.8)
    box.add_child(tagline)

    var controls := Label.new()
    controls.text = str(GameState.world.get("controls_help", ""))
    controls.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    controls.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    controls.add_theme_font_size_override("font_size", 13)
    controls.modulate = Color(1, 1, 1, 0.6)
    box.add_child(controls)

    var start := Button.new()
    start.text = "Start"
    start.custom_minimum_size = Vector2(0, 46)
    start.pressed.connect(GameState.start_game)
    box.add_child(start)

    var quit := Button.new()
    quit.text = "Quit"
    quit.pressed.connect(func(): get_tree().quit())
    box.add_child(quit)
    start.grab_focus()
