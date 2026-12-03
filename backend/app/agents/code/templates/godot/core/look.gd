extends RefCounted
## Shared look for characters and objects: sprite, soft shadow, animation, hit flash, light.
## Everything falls back to simple shapes when the art pack has no texture for an id.
##
## Characters are single images, so they are animated by a shader ("paper doll"): below the hips the
## two halves of the sprite swing and lift in turn like legs, the body sways and leans, and it breathes
## when idle. Attacks lunge, hits knock back, and deaths topple and fade.

const BODY_SHADER := """
shader_type canvas_item;

uniform float walk = 0.0;     // 0 standing .. 1 full stride
uniform float phase = 0.0;    // stride cycle, radians
uniform float breathe = 0.0;  // idle cycle, radians
uniform float lean = 0.0;     // -1 .. 1, upper body leans forward when moving or attacking
uniform float hip = 0.66;     // where the legs start (0 top .. 1 bottom of the image)
uniform float feet = 0.92;
uniform float center = 0.5;   // the gap between the legs (measured from the image)

void fragment() {
    vec2 uv = UV;
    float legs = smoothstep(hip - 0.05, hip + 0.05, uv.y);
    float below = clamp((uv.y - hip) / (feet - hip), 0.0, 1.0);
    // -1 .. 1 across the gap between the legs, blended so a foot near the middle doesn't tear.
    float side = clamp((center - uv.x) * 14.0, -1.0, 1.0);
    float stride = sin(phase) * side;
    // Legs: each side swings opposite to the other and the forward one lifts a little.
    uv.x -= legs * stride * 0.085 * walk * below;
    uv.y += legs * max(0.0, stride) * 0.025 * walk * below;
    // Upper body: lean, a little sway with each step, and breathing.
    float above = 1.0 - legs;
    float height = clamp(hip - uv.y, 0.0, 1.0);
    uv.x -= above * (lean * 0.06 + sin(phase * 2.0) * 0.01 * walk) * height;
    uv.y += above * sin(breathe) * 0.008 * height;
    vec4 color = texture(TEXTURE, uv);
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) {
        color.a = 0.0;
    }
    COLOR = color * COLOR;
    NORMAL_MAP = texture(NORMAL_TEXTURE, uv).rgb;
}
"""

static var _body_shader: Shader = null


## Add a sprite for art asset `id`, `width_tiles` wide. Returns null when there is no art.
## `upright` sprites are drawn in 3/4 front view: they stand on the node's position (feet on the shadow).
static func make_sprite(owner: Node2D, id: String, width_tiles: float, upright: bool = false) -> Sprite2D:
    var tex: Texture2D = GameState.lit_texture(id)
    if tex == null:
        return null
    var sprite := Sprite2D.new()
    sprite.texture = tex
    var factor := width_tiles * GameState.TILE / float(tex.get_width())
    sprite.scale = Vector2(factor, factor)
    if upright:
        sprite.offset = Vector2(0, -tex.get_height() * 0.32)
    owner.add_child(sprite)
    return sprite


## A character sprite that walks, breathes and leans (see BODY_SHADER).
static func make_character(owner: Node2D, id: String, width_tiles: float) -> Sprite2D:
    var sprite := make_sprite(owner, id, width_tiles, true)
    if sprite == null:
        return null
    if _body_shader == null:
        _body_shader = Shader.new()
        _body_shader.code = BODY_SHADER
    var material := ShaderMaterial.new()
    material.shader = _body_shader
    material.set_shader_parameter("center", _leg_center(id))
    sprite.material = material
    sprite.set_meta("walk", 0.0)
    sprite.set_meta("phase", randf() * TAU)
    return sprite


static func breathe_of(time: float) -> float:
    return time * 2.4


static var _leg_centers: Dictionary = {}


## Where the gap between a character's legs is (0..1 across the image): the middle of what is drawn
## between hip and feet, so the walk splits the legs there and not through one of them.
static func _leg_center(id: String) -> float:
    if _leg_centers.has(id):
        return _leg_centers[id]
    var center := 0.5
    var tex: Texture2D = GameState.texture(id)
    var image: Image = tex.get_image() if tex != null else null
    if image != null:
        var total := 0.0
        var weighted := 0.0
        var w := image.get_width()
        var h := image.get_height()
        for y in range(int(h * 0.7), int(h * 0.92), 2):
            for x in range(0, w, 2):
                var a := image.get_pixel(x, y).a
                total += a
                weighted += a * x
        if total > 0.0:
            center = weighted / total / float(w)
    _leg_centers[id] = center
    return center


## A soft oval shadow under something `radius` pixels wide.
static func shadow(canvas: CanvasItem, radius: float) -> void:
    var points := PackedVector2Array()
    for i in 18:
        var angle := TAU * i / 18.0
        points.append(Vector2(cos(angle) * radius, sin(angle) * radius * 0.42 + radius * 0.55))
    canvas.draw_colored_polygon(points, Color(0, 0, 0, 0.32))


## Walking, breathing, leaning and hit flash for a character sprite. `speed` is how fast it moves
## (pixels per second), so strides keep pace with the ground.
static func animate(sprite: Sprite2D, base_scale: Vector2, moving: bool, time: float, flash: float, speed: float = 0.0) -> void:
    if sprite == null:
        return
    var delta := 1.0 / 60.0
    var glow := 1.0 + flash * 10.0
    sprite.modulate = Color(glow, glow, glow, sprite.modulate.a)
    var material := sprite.material as ShaderMaterial
    if material == null:
        # Props and fallbacks: the simple bob.
        var bob := sin(time * 14.0) if moving else sin(time * 2.5) * 0.25
        sprite.position.y = -absf(bob) * 2.0
        sprite.scale = base_scale * Vector2(1.0 + bob * 0.05, 1.0 - bob * 0.05)
        return
    var walk: float = lerpf(float(sprite.get_meta("walk", 0.0)), 1.0 if moving else 0.0, 0.18)
    var stride_speed := clampf(speed / GameState.TILE, 2.0, 8.0) * 2.2 if moving else 0.0
    var phase: float = float(sprite.get_meta("phase", 0.0)) + stride_speed * delta
    sprite.set_meta("walk", walk)
    sprite.set_meta("phase", phase)
    material.set_shader_parameter("walk", walk)
    material.set_shader_parameter("phase", phase)
    material.set_shader_parameter("breathe", time * 2.4)
    var lunge: float = float(sprite.get_meta("lunge", 0.0))
    material.set_shader_parameter("lean", (walk * 0.35 + lunge) * (-1.0 if sprite.flip_h else 1.0))
    # A bounce with each step (twice per stride) and a side-to-side waddle, readable at game size.
    sprite.position.y = -absf(sin(phase)) * 4.0 * walk + float(sprite.get_meta("knock_y", 0.0))
    sprite.position.x = float(sprite.get_meta("knock_x", 0.0))
    sprite.rotation = sin(phase) * 0.08 * walk
    sprite.scale = base_scale * Vector2(1.0, 1.0 + sin(breathe_of(time)) * 0.012 * (1.0 - walk))


## Lean into an attack towards `direction` (the shader leans the body; the sprite steps forward).
static func lunge(sprite: Sprite2D, direction: Vector2) -> void:
    if sprite == null or not sprite.is_inside_tree():
        return
    var tween := sprite.create_tween()
    tween.tween_method(func(v: float): sprite.set_meta("lunge", v), 0.0, 1.0, 0.08)
    tween.tween_method(func(v: float): sprite.set_meta("lunge", v), 1.0, 0.0, 0.18)
    var step := direction.normalized() * 5.0
    var knock := sprite.create_tween()
    knock.tween_method(func(v: Vector2): _set_knock(sprite, v), Vector2.ZERO, step, 0.08)
    knock.tween_method(func(v: Vector2): _set_knock(sprite, v), step, Vector2.ZERO, 0.18)


## Jolt away from a hit coming from `from`.
static func knockback(sprite: Sprite2D, owner: Node2D, from: Vector2) -> void:
    if sprite == null or not sprite.is_inside_tree():
        return
    var away := (owner.global_position - from).normalized() * 6.0
    if away == Vector2.ZERO:
        away = Vector2(0, -4)
    var tween := sprite.create_tween()
    tween.tween_method(func(v: Vector2): _set_knock(sprite, v), Vector2.ZERO, away, 0.06)
    tween.tween_method(func(v: Vector2): _set_knock(sprite, v), away, Vector2.ZERO, 0.2)


static func _set_knock(sprite: Sprite2D, offset: Vector2) -> void:
    if is_instance_valid(sprite):
        sprite.set_meta("knock_x", offset.x)
        sprite.set_meta("knock_y", offset.y)


## Leave a toppling, fading body where `owner` died (the owner itself can be freed right away).
static func death(owner: Node2D, sprite: Sprite2D) -> void:
    if sprite == null or owner.get_parent() == null:
        return
    var body := Node2D.new()
    body.global_position = owner.global_position
    owner.get_parent().add_child(body)
    sprite.reparent(body, false)
    sprite.material = null
    var side := -1.0 if sprite.flip_h else 1.0
    var tween := body.create_tween().set_parallel(true)
    tween.tween_property(sprite, "rotation", side * 1.45, 0.45).set_trans(Tween.TRANS_QUAD).set_ease(Tween.EASE_IN)
    tween.tween_property(sprite, "position", Vector2(side * 10.0, 4.0), 0.45)
    tween.tween_property(sprite, "modulate", Color(0.55, 0.5, 0.5, 0.0), 1.6).set_delay(0.5)
    tween.chain().tween_callback(body.queue_free)


## A round, soft light texture (white in the middle, clear at the edge), 256 px wide.
static func light_texture() -> Texture2D:
    var gradient := Gradient.new()
    gradient.set_color(0, Color(1, 1, 1, 1))
    gradient.set_color(1, Color(1, 1, 1, 0))
    var texture := GradientTexture2D.new()
    texture.gradient = gradient
    texture.width = 256
    texture.height = 256
    texture.fill = GradientTexture2D.FILL_RADIAL
    texture.fill_from = Vector2(0.5, 0.5)
    texture.fill_to = Vector2(0.5, 0.0)
    return texture


## A light that follows its parent, `radius_tiles` tiles wide.
static func make_light(owner: Node2D, radius_tiles: float, color: Color) -> PointLight2D:
    var light := PointLight2D.new()
    light.texture = light_texture()
    light.texture_scale = radius_tiles * GameState.TILE / 128.0
    light.color = color
    light.energy = 0.0
    # Height above the ground: with normal-mapped art, a light at height 0 only grazes flat surfaces.
    light.height = radius_tiles * GameState.TILE * 0.45
    owner.add_child(light)
    return light
