extends Node
## Game rules for a level. game/rules.gd extends this and overrides the on_* hooks
## to track objectives and decide when the player wins or loses.

var level_id := ""
var elapsed := 0.0  # seconds since the level started


func _ready() -> void:
    _setup()


## Override: set starting values.
func _setup() -> void:
    pass


func _process(delta: float) -> void:
    elapsed += delta
    update(delta)


# ---------- Hooks to override ----------

func on_level_started(_level_id: String) -> void:
    pass


func on_item_collected(_item: String, _amount: int) -> void:
    pass


func on_enemy_killed(_enemy_id: String) -> void:
    pass


func on_objective_reached(_objective: String) -> void:
    pass


func on_zone_entered(_zone_id: String, _zone_type: String) -> void:
    pass


func on_npc_talked(_npc_id: String) -> void:
    pass


## Return false to keep the player from leaving through an exit (e.g. objectives unfinished).
func can_exit(_target: String) -> bool:
    return true


## Called every frame.
func update(_delta: float) -> void:
    pass


# ---------- Helpers ----------

func win(text: String = "You win!") -> void:
    GameState.win(text)


func lose(text: String = "Game over") -> void:
    GameState.lose(text)


func say(text: String) -> void:
    GameState.say(text)


func set_objectives(texts: Array) -> void:
    GameState.set_objectives(texts)


func complete_objective(text: String) -> void:
    GameState.complete_objective(text)


func all_objectives_done() -> bool:
    return GameState.all_objectives_done()


func item_count(item: String) -> int:
    return GameState.item_count(item)


func give_item(item: String, amount: int = 1) -> void:
    GameState.add_item(item, amount)


func take_item(item: String, amount: int = 1) -> bool:
    return GameState.use_item(item, amount)


func set_night(night: bool) -> void:
    if GameState.is_night != night:
        GameState.is_night = night
        say("Night falls..." if night else "Dawn breaks.")


func is_night() -> bool:
    return GameState.is_night


func enemies_alive() -> int:
    return get_tree().get_nodes_in_group("enemies").size()


func get_player():
    return get_tree().get_first_node_in_group("player")


## Spawn an enemy a few tiles away from the player.
func spawn_enemy_near_player(enemy_id: String, distance_tiles: float = 6.0) -> void:
    var player = get_player()
    if player == null:
        return
    var angle := randf() * TAU
    GameState.spawn_enemy(enemy_id, player.global_position + Vector2(cos(angle), sin(angle)) * distance_tiles * GameState.TILE)
