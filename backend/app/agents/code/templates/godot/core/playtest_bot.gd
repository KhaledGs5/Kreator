extends Node
## Play-test bot: plays the current level with real inputs (move keys, abilities,
## interact) and prints a JSON report of what happened. Used by Kreator's Testing agent.

const LEVEL_TIME_LIMIT := 180.0  # seconds of game time per level
const STUCK_SECONDS := 12.0  # give up on a target after this long without getting closer
const ENGAGE_RANGE_TILES := 4.0  # fight enemies this close instead of walking past them
const MELEE_DISTANCE_TILES := 1.0
const GIVE_UP_ON_ENEMY_SECONDS := 15.0
const MOVE_ACTIONS := ["move_left", "move_right", "move_up", "move_down"]
const ATTACK_WORDS := ["attack", "strike", "shoot", "swing", "slash", "fire", "melee", "blast", "hit", "punch",
    "throw", "stab", "smash", "kick", "bash", "cut", "shot", "gun", "bow", "spell", "bolt", "bite", "claw"]
const HEAL_WORDS := ["heal", "medkit", "bandage", "potion", "rest", "aid", "cure", "patch"]

var level = null
var player = null
var grid := AStarGrid2D.new()
var targets: Array = []  # [{"kind": String, "ref": String, "cell": Vector2i}]
var target_index := 0
var path := PackedVector2Array()
var path_index := 0
var repath_in := 0.0
var best_distance := INF
var progress_time := 0.0
var time := 0.0
var last_health := 0.0
var exit_wait := 0.0
var detour_until := 0.0
var detour_direction := Vector2.ZERO
var attack_ids: Array = []
var heal_ids: Array = []
var ignored_enemies: Array = []
var engaged_enemy = null
var engaged_time := 0.0
var finished := false
var report := {}
var _release_interact := false


func _ready() -> void:
    player = level.player
    var layout: Dictionary = level.data.get("layout", {})
    _build_grid(layout)
    _plan_targets(layout)
    _classify_abilities()
    last_health = player.health
    report = {
        "level": str(level.data.get("id", "")),
        "outcome": "",
        "seconds": 0.0,
        "deaths": 0,
        "rule_losses": [],
        "damage_taken": 0.0,
        "min_health_pct": 100.0,
        "enemies_total": get_tree().get_nodes_in_group("enemies").size(),
        "enemies_killed": 0,
        "items_total": _count_kinds(layout, ["item", "resource"]),
        "items_collected": 0,
        "unreachable": [],
        "exit_blocked_seconds": 0.0,
        "abilities_used": {},
    }
    GameState.game_ended.connect(_on_game_ended)
    GameState.item_added.connect(_on_item_added)
    GameState.enemy_died.connect(_on_enemy_died)
    tree_exiting.connect(_on_leaving)


func _build_grid(layout: Dictionary) -> void:
    var size := Vector2i(int(layout.get("grid_width", 32)), int(layout.get("grid_height", 20)))
    grid.region = Rect2i(Vector2i.ZERO, size)
    grid.cell_size = Vector2(GameState.TILE, GameState.TILE)
    grid.offset = Vector2(GameState.TILE, GameState.TILE) * 0.5
    grid.diagonal_mode = AStarGrid2D.DIAGONAL_MODE_ONLY_IF_NO_OBSTACLES
    grid.update()
    for zone in layout.get("zones", []):
        if str(zone.get("type", "")) in level.SOLID_ZONES:
            var rect := Rect2i(int(zone.get("x", 0)), int(zone.get("y", 0)), int(zone.get("w", 1)), int(zone.get("h", 1)))
            grid.fill_solid_region(rect.intersection(grid.region), true)
    # Building walls and big props.
    for cell in level.solid_cells.keys():
        if grid.region.has_point(cell):
            grid.set_point_solid(cell, true)


func _plan_targets(layout: Dictionary) -> void:
    var stops: Array = []
    var exit_stop = null
    for placement in layout.get("placements", []):
        var kind := str(placement.get("kind", ""))
        var stop := {
            "kind": kind,
            "ref": str(placement.get("ref", "")),
            "cell": Vector2i(int(placement.get("x", 0)), int(placement.get("y", 0))),
        }
        if kind in ["item", "resource", "objective", "npc"]:
            stops.append(stop)
        elif kind == "exit" and exit_stop == null:
            exit_stop = stop
    # Visit the nearest unvisited stop each time, then go to the exit.
    var here := _player_cell()
    while not stops.is_empty():
        var best := 0
        for i in stops.size():
            var candidate: Vector2i = stops[i]["cell"]
            var current: Vector2i = stops[best]["cell"]
            if Vector2(candidate - here).length() < Vector2(current - here).length():
                best = i
        here = stops[best]["cell"]
        targets.append(stops[best])
        stops.remove_at(best)
    if exit_stop != null:
        targets.append(exit_stop)


func _classify_abilities() -> void:
    for id in player.abilities.keys():
        var name := str(id).to_lower()
        if _matches(name, HEAL_WORDS):
            heal_ids.append(id)
        elif _matches(name, ATTACK_WORDS):
            attack_ids.append(id)
    if attack_ids.is_empty():
        for id in player.abilities.keys():
            if not id in heal_ids:
                attack_ids.append(id)


func _matches(text: String, words: Array) -> bool:
    for word in words:
        if word in text:
            return true
    return false


func _count_kinds(layout: Dictionary, kinds: Array) -> int:
    var count := 0
    for placement in layout.get("placements", []):
        if str(placement.get("kind", "")) in kinds:
            count += 1
    return count


func _player_cell() -> Vector2i:
    var at: Vector2 = player.global_position
    var cell := Vector2i((at / GameState.TILE).floor())
    return cell.clamp(grid.region.position, grid.region.end - Vector2i.ONE)


func _cell_center(cell: Vector2i) -> Vector2:
    return (Vector2(cell) + Vector2(0.5, 0.5)) * GameState.TILE


func _physics_process(delta: float) -> void:
    if finished or player == null or not is_instance_valid(player):
        return
    time += delta
    if _release_interact:
        Input.action_release("interact")
        _release_interact = false
    _track_health()
    if time > LEVEL_TIME_LIMIT:
        _finish("timeout")
        GameState.playtest_next()
        return

    if player.health < player.max_health * 0.4:
        _use(heal_ids)
    var enemy = _nearest_enemy(ENGAGE_RANGE_TILES)
    if enemy == null:
        player.aim_target = null
        engaged_enemy = null
        _move(delta)
        return
    # Fight: close in, aim and attack. Give up on an enemy that takes too long so the level can go on.
    if enemy != engaged_enemy:
        engaged_enemy = enemy
        engaged_time = 0.0
    engaged_time += delta
    if engaged_time > GIVE_UP_ON_ENEMY_SECONDS:
        ignored_enemies.append(enemy)
        engaged_enemy = null
        _move(delta)
        return
    player.aim_target = enemy.global_position
    _use(attack_ids)
    var offset: Vector2 = enemy.global_position - player.global_position
    _steer(offset if offset.length() > MELEE_DISTANCE_TILES * GameState.TILE else Vector2.ZERO)
    progress_time = time


func _move(delta: float) -> void:
    if time < detour_until:
        # detour_direction is a unit vector; scale it so _steer doesn't treat it as "no movement".
        _steer(detour_direction * GameState.TILE)
        return
    if target_index >= targets.size():
        _steer(Vector2.ZERO)
        return
    var target: Dictionary = targets[target_index]
    var goal := _cell_center(target["cell"])
    var distance: float = player.global_position.distance_to(goal)

    if distance < GameState.TILE * 0.6:
        match str(target["kind"]):
            "npc":
                Input.action_press("interact")
                _release_interact = true
                _advance()
            "exit":
                # Still in the level, so the exit is blocked: step off and try again.
                exit_wait += delta
                report["exit_blocked_seconds"] = snappedf(exit_wait, 0.1)
                if fmod(exit_wait, 3.0) < delta:
                    detour_direction = (player.global_position - goal).normalized().rotated(PI / 2.0)
                    if detour_direction == Vector2.ZERO:
                        detour_direction = Vector2.LEFT
                    detour_until = time + 0.4
            _:
                _advance()
        return

    if distance < best_distance - GameState.TILE * 0.5:
        best_distance = distance
        progress_time = time
    if time - progress_time > STUCK_SECONDS:
        if str(target["kind"]) == "exit":
            # Never give up on the exit: wiggle free and try again.
            if not ("exit:" + str(target["ref"])) in report["unreachable"]:
                report["unreachable"].append("exit:" + str(target["ref"]))
            detour_direction = Vector2.from_angle(randf() * TAU)
            detour_until = time + 1.0
            progress_time = time
            best_distance = INF
            path = PackedVector2Array()
        else:
            report["unreachable"].append("%s:%s" % [target["kind"], target["ref"]])
            _advance()
        return

    repath_in -= delta
    if repath_in <= 0.0 or path_index >= path.size():
        path = grid.get_point_path(_player_cell(), target["cell"], true)
        path_index = 1
        repath_in = 1.0
    while path_index < path.size() and player.global_position.distance_to(path[path_index]) < GameState.TILE * 0.35:
        path_index += 1
    var waypoint: Vector2 = path[path_index] if path_index < path.size() else goal
    _steer(waypoint - player.global_position)


func _advance() -> void:
    target_index += 1
    best_distance = INF
    progress_time = time
    path = PackedVector2Array()


func _steer(direction: Vector2) -> void:
    var d := direction.normalized() if direction.length() > 2.0 else Vector2.ZERO
    _set_axis("move_right", maxf(d.x, 0.0))
    _set_axis("move_left", maxf(-d.x, 0.0))
    _set_axis("move_down", maxf(d.y, 0.0))
    _set_axis("move_up", maxf(-d.y, 0.0))


func _set_axis(action: String, strength: float) -> void:
    if strength > 0.05:
        Input.action_press(action, strength)
    else:
        Input.action_release(action)


func _use(ids: Array) -> void:
    for id in ids:
        if player.use_ability(id):
            report["abilities_used"][id] = int(report["abilities_used"].get(id, 0)) + 1


func _nearest_enemy(range_tiles: float):
    var best = null
    var best_distance_px := range_tiles * GameState.TILE
    for enemy in get_tree().get_nodes_in_group("enemies"):
        if enemy in ignored_enemies:
            continue
        var d: float = enemy.global_position.distance_to(player.global_position)
        if d < best_distance_px:
            best = enemy
            best_distance_px = d
    return best


func _track_health() -> void:
    if player.health < last_health:
        report["damage_taken"] = snappedf(float(report["damage_taken"]) + last_health - player.health, 0.1)
    last_health = player.health
    var pct: float = 100.0 * player.health / maxf(player.max_health, 1.0)
    report["min_health_pct"] = snappedf(minf(float(report["min_health_pct"]), pct), 0.1)


func _on_game_ended(title: String, text: String) -> void:
    if finished:
        return
    if title == "Victory":
        _finish("won")
        GameState.playtest_next()
    elif player != null and is_instance_valid(player) and player.health <= 0.0:
        # The player died: count it and keep playing to see how far a persistent player gets.
        report["deaths"] = int(report["deaths"]) + 1
        player.health = player.max_health
        last_health = player.health
    else:
        report["rule_losses"].append(text)


func _on_item_added(_item: String, amount: int) -> void:
    report["items_collected"] = int(report["items_collected"]) + amount


func _on_enemy_died(_enemy_id: String) -> void:
    report["enemies_killed"] = int(report["enemies_killed"]) + 1


func _on_leaving() -> void:
    if not finished:
        _finish("exited")


func _finish(outcome: String) -> void:
    finished = true
    _steer(Vector2.ZERO)
    var incomplete: Array = []
    for objective in GameState.objectives:
        if not objective["done"]:
            incomplete.append(objective["text"])
    report["outcome"] = outcome
    report["seconds"] = snappedf(time, 0.1)
    report["objectives_total"] = GameState.objectives.size()
    report["objectives_incomplete"] = incomplete
    print("PLAYTEST_LEVEL " + JSON.stringify(report))
