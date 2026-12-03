extends CanvasLayer
## Screen-wide atmosphere for one level, set by the Atmosphere Director (data/art.json "atmosphere"):
## drifting fog that moves with the world, a soft colour grade, a vignette, and weather particles
## (rain, fog, dust, snow, ash or embers). Drawn above the level and below the HUD.

const FOG_SHADER := """
shader_type canvas_item;

uniform float fog = 0.2;
uniform vec4 fog_color : source_color = vec4(0.72, 0.74, 0.78, 1.0);
uniform vec4 tint : source_color = vec4(1.0);
uniform float tint_amount = 0.1;
uniform float vignette = 0.35;
uniform vec2 offset = vec2(0.0);
uniform vec2 view_size = vec2(1280.0, 720.0);

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }

float noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x), mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}

float fbm(vec2 p) {
    float value = 0.0;
    float amplitude = 0.5;
    for (int k = 0; k < 4; k++) {
        value += amplitude * noise(p);
        p *= 2.0;
        amplitude *= 0.5;
    }
    return value;
}

void fragment() {
    vec2 world = (UV * view_size + offset) / 260.0;
    float haze = fbm(world + vec2(TIME * 0.025, TIME * 0.012));
    float fog_alpha = fog * smoothstep(0.3, 0.8, haze);
    float a = clamp(fog_alpha + tint_amount, 0.0, 1.0);
    vec3 col = mix(tint.rgb, fog_color.rgb, fog_alpha / max(a, 0.001));
    vec2 centred = (UV - 0.5) * vec2(1.0, 0.8);
    float dark = vignette * smoothstep(0.25, 0.75, length(centred) * 1.25);
    // Over the scene: (scene * (1 - a) + col * a) * (1 - dark)
    float out_a = 1.0 - (1.0 - a) * (1.0 - dark);
    COLOR = vec4(col * a * (1.0 - dark) / max(out_a, 0.001), out_a);
}
"""

var mood: Dictionary = {}
var _fog: ColorRect
var _material: ShaderMaterial
var _weather: CPUParticles2D


func _ready() -> void:
    layer = 5
    var view := get_viewport().get_visible_rect().size
    _fog = ColorRect.new()
    _fog.size = view
    _fog.mouse_filter = Control.MOUSE_FILTER_IGNORE
    _material = ShaderMaterial.new()
    var shader := Shader.new()
    shader.code = FOG_SHADER
    _material.shader = shader
    _material.set_shader_parameter("view_size", view)
    # In the 2.5D view the 3D world has its own depth fog; this layer keeps the weather, grade and vignette.
    _material.set_shader_parameter("fog", 0.0 if GameState.stage_data.size() > 0 else float(mood.get("fog", 0.15)))
    _material.set_shader_parameter("vignette", float(mood.get("vignette", 0.35)))
    var tint := str(mood.get("tint", ""))
    _material.set_shader_parameter("tint", Color.html(tint) if Color.html_is_valid(tint) else Color(1, 1, 1))
    _material.set_shader_parameter("tint_amount", 0.1 if Color.html_is_valid(tint) else 0.0)
    _fog.material = _material
    add_child(_fog)
    _weather = _make_weather(str(mood.get("weather", "clear")), view)
    if _weather != null:
        add_child(_weather)


func _process(_delta: float) -> void:
    var camera := get_viewport().get_camera_2d()
    if camera != null:
        # Fog drifts with the world, not with the screen.
        _material.set_shader_parameter("offset", camera.get_screen_center_position() * camera.zoom)
    var night := GameState.is_night
    var base := Color(0.72, 0.74, 0.78)
    _material.set_shader_parameter("fog_color", base * (0.35 if night else 1.0))


func _streak(width: int, height: int) -> Texture2D:
    var image := Image.create(width, height, false, Image.FORMAT_RGBA8)
    for y in height:
        var fade := 1.0 - absf(y / float(height) - 0.5) * 2.0
        for x in width:
            image.set_pixel(x, y, Color(1, 1, 1, fade))
    return ImageTexture.create_from_image(image)


func _make_weather(kind: String, view: Vector2) -> CPUParticles2D:
    if kind == "clear" or kind == "fog":
        return null
    var p := CPUParticles2D.new()
    p.emission_shape = CPUParticles2D.EMISSION_SHAPE_RECTANGLE
    p.position = Vector2(view.x / 2.0, -20.0)
    p.emission_rect_extents = Vector2(view.x * 0.6, 10.0)
    p.gravity = Vector2.ZERO
    p.local_coords = false
    match kind:
        "rain":
            p.amount = 420
            p.lifetime = 0.75
            p.texture = _streak(2, 26)
            p.particle_flag_align_y = true
            p.direction = Vector2(0.18, 1.0)
            p.spread = 3.0
            p.initial_velocity_min = 950.0
            p.initial_velocity_max = 1150.0
            p.color = Color(0.75, 0.82, 0.95, 0.45)
        "snow":
            p.amount = 220
            p.lifetime = 9.0
            p.direction = Vector2(0.1, 1.0)
            p.spread = 25.0
            p.initial_velocity_min = 50.0
            p.initial_velocity_max = 95.0
            p.scale_amount_min = 2.0
            p.scale_amount_max = 4.0
            p.color = Color(1, 1, 1, 0.8)
        "ash":
            p.amount = 140
            p.lifetime = 10.0
            p.direction = Vector2(0.3, 1.0)
            p.spread = 30.0
            p.initial_velocity_min = 30.0
            p.initial_velocity_max = 60.0
            p.scale_amount_min = 1.5
            p.scale_amount_max = 3.0
            p.color = Color(0.55, 0.55, 0.55, 0.6)
        "dust":
            p.amount = 90
            p.lifetime = 12.0
            p.position = Vector2(-20.0, view.y / 2.0)
            p.emission_rect_extents = Vector2(10.0, view.y * 0.6)
            p.direction = Vector2(1.0, 0.15)
            p.spread = 12.0
            p.initial_velocity_min = 60.0
            p.initial_velocity_max = 120.0
            p.scale_amount_min = 1.5
            p.scale_amount_max = 3.5
            p.color = Color(0.85, 0.75, 0.55, 0.35)
        "embers":
            p.amount = 70
            p.lifetime = 7.0
            p.position = Vector2(view.x / 2.0, view.y + 20.0)
            p.direction = Vector2(0.15, -1.0)
            p.spread = 25.0
            p.initial_velocity_min = 40.0
            p.initial_velocity_max = 90.0
            p.scale_amount_min = 1.5
            p.scale_amount_max = 3.0
            p.color = Color(1.0, 0.55, 0.2, 0.85)
        _:
            p.queue_free()
            return null
    p.preprocess = p.lifetime  # already falling when the level starts
    return p
