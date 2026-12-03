# Kreator – Agentic AI Game Creation Studio

Describe a game in natural language; Kreator coordinates AI agents to plan, design, generate, test and package it.

## Backend (Phase 1)

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Set DATABASE_URL in backend/.env (see .env.example), then:
python -m scripts.create_db   # creates the 'kreator' database
alembic upgrade head          # creates the tables
uvicorn app.main:app --reload
```

- API: http://127.0.0.1:8000
- Swagger UI: http://127.0.0.1:8000/docs
- Tests: `pytest`

### Endpoints

| Method | Path               | Description                    |
|--------|--------------------|--------------------------------|
| GET    | `/api/v1/health`   | Backend status                 |
| POST   | `/api/v1/projects` | Create a game project          |
| GET    | `/api/v1/projects` | List projects (`skip`, `limit`) |
| GET    | `/api/v1/projects/{id}` | Get a project             |
| PATCH  | `/api/v1/projects/{id}` | Update a project          |
| DELETE | `/api/v1/projects/{id}` | Delete a project          |
| POST   | `/api/v1/projects/{id}/generate` | Start the agent team writing a GDD (202) |
| GET    | `/api/v1/projects/{id}/runs/latest` | Live progress of the latest run |
| GET    | `/api/v1/projects/{id}/gdd` | Latest Game Design Document |

### Free LLM providers

Kreator runs on free-tier models. Add at least one key to `backend/.env`:

```
GROQ_API_KEY=...      # https://console.groq.com (no card)
GEMINI_API_KEY=...    # https://aistudio.google.com (no card)
OPENROUTER_API_KEY=... # optional
```

`app/llm/router.py` routes each request across the models listed in `app/llm/models.py`:
a rate-limited or overloaded model is put on cooldown and the next one is tried, and
replies are validated against Pydantic schemas (invalid JSON is sent back for repair).

### GDD agent workflow (`app/agents/gdd`)

Concept agent → 5 section agents in parallel (gameplay, progression, narrative, art & audio,
technical) → critic agent → only flagged sections are revised → merge into a versioned document.
Each step is stored as an `AgentTask`, which the studio shows live.

### World & characters workflow (`app/agents/design`)

Built from the latest GDD (`POST /projects/{id}/design`, result at `GET /projects/{id}/world`):

- **Plan:** World Architect (3 connected levels) ‖ Character Lead (player, enemies, NPCs with ids)
- **Build:** one Level Designer per level ‖ Player, Enemy and NPC designers, all in parallel
- **Review → revise → merge**, as in the GDD workflow

Levels are tile-grid layouts (zone rectangles + placements) so they can be drawn, validated and
later turned into engine scenes. Schemas reject impossible layouts (out of bounds, not exactly one
player spawn), and per-agent `check` functions reject cross-document mistakes (an enemy placed in a
level that isn't in the roster, an exit to a level that doesn't exist); the model is asked to fix them.
Shared run machinery lives in `app/agents/runtime.py`.

## Frontend

React + TypeScript (Vite). Requires the backend running on port 8000; `/api` is proxied to it.

```powershell
cd frontend
npm install
npm run dev        # http://localhost:5173
npm run build      # typecheck + production build
```

Pages: Studio (all games), New game (describe an idea), Game detail (idea, agent pipeline, edit, delete).

### Architecture

Routes (`app/api/routes`) → services (`app/services`) → agents (`app/agents`, later).
Routes contain no AI or business logic.

### Code workflow (`app/agents/code`)

Turns the GDD and world into a playable **Godot 4** 2D project (`POST /projects/{id}/code`):

- **Fixed framework** (`templates/godot/core`): level builder from the tile-grid data, player/enemy/rules
  base classes with a small helper API, pickups, exits, NPCs, HUD, menus, runtime input map.
- **Build:** Player, one Enemy programmer per enemy type, and Rules programmer write only `game/*.gd`, in
  parallel. Static checks (`lint.py`) reject Godot 3 syntax, missing state functions, unknown items/ids.
- **Check:** Godot runs headless in smoke-test mode: loads every level, fires every ability, runs every
  enemy, then plays each level through (collect everything, kill everything, let time pass) and verifies
  every objective completes and every exit opens.
- **Fix:** each engine error is attributed to the agent-written file it came from and sent back to that
  agent (up to 3 rounds).
- **Package:** saved as a versioned document, written to `generated/<game>/`, downloadable as a zip
  (`GET /projects/{id}/code/download`) or opened in Godot (`POST /projects/{id}/code/launch`).

Godot is looked up via `GODOT_PATH`, then `tools/godot/`, then `PATH`. Without it the engine check is skipped.

### Testing workflow (`app/agents/testing`)

`POST /projects/{id}/test`, report at `GET /projects/{id}/test`:

- **Play-test:** `core/playtest_bot.gd` plays every level in Godot with the real controls (A* pathing over the
  tile grid, fights nearby enemies with the player's attack abilities, waits at locked exits). Runs headless with
  `--fixed-fps 60` and a fixed random seed, so a run takes seconds and is repeatable.
- **Analyse:** the Testing agent reads the per-level numbers (outcome, time, deaths, lowest health, kills,
  blocked exits) and names problems, each tied to the files that should change.
- **Balance:** critical/major problems go back to the owning code agents; the result must pass the engine check.
- **Re-test:** changes are kept only if the bot does better (levels finished, then deaths, then lowest health);
  otherwise they're undone. A second round runs unless every level is finished with at most one death.

### Build workflow (`app/agents/build`)

`POST /projects/{id}/build`: the Game Builder writes a store page, Godot verifies the final game, and a portable
Windows build (game + Godot runtime + `Play.bat`) is zipped to `generated/<game>-builds/`, downloadable at
`GET /projects/{id}/build/download`.

## The full pipeline

Idea → GDD → world & characters → Godot code → play-test & balance → release build, each step a team of small
agents on free models, each step versioned and re-runnable from the studio.

### Art workflow (`app/agents/art`)

`POST /projects/{id}/art` (optional, any time after the world design; result at `GET /projects/{id}/art`):

- **Plan:** the Art Director sets one style: palette, outline colour, muted ground colours, drawing rules,
  day/night lighting, and 2-4 props per zone type.
- **Paint** (when `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` are set; free Cloudflare account):
  ground, character, item and prop painters (text models) write one prompt per asset; code adds a fixed camera,
  framing and style line so the set matches; FLUX.1 schnell on Cloudflare Workers AI paints each one (about 2-3
  s, ~58 of the 10,000 free daily "neurons", so a full pack of ~50 assets fits a few times a day). Then, on this
  machine: `rembg` cuts the background out, sprites are trimmed and placed like the SVG canvas (feet at 92%),
  ground textures are made seamless and calmed (contrast capped) so characters stand out, and everything is
  stored as WebP (about 0.8 MB per pack). A prompt the safety filter refuses is reworded by a text agent, then
  reduced to the asset's name. Anything that still can't be painted, or everything once the day's free images
  run out, is drawn as SVG instead. `ART_MODE=vector` always draws. Characters are painted twice
  (`ART_CANDIDATES`, default 2) and the vision critic keeps the better option. Every painted image also gets a
  normal map (from its brightness and silhouette) so the game's lights shade it.
- **Atmosphere:** in parallel, the Atmosphere Director sets each level's weather (rain, fog, dust, snow, ash,
  embers), drifting fog, colour grade, vignette and sun strength. Editable later as the `art.atmosphere` change
  target ("make it rain in the hospital").
- **Draw:** tile, character, item and prop artists draw SVG in parallel (64x64 canvas; tiles top-down and
  seamless, characters and props in 3/4 front view). Code repairs what it can measure: colours are snapped to
  the palette and tiles are softened until they're calm enough to sit behind sprites. Every drawing must parse
  safely (Godot crashes on bad SVG), stay simple vector shapes, and sprites must stand out from the ground.
- **Check:** Godot renders a contact sheet (tiles repeated 2x2 to show seams) and screenshots of the game
  wearing the art: a real window when the display is awake, otherwise a headless preview (`preview.gd`).
- **Review / revise:** a vision model (Gemini) looks at both and flags assets by id; only those are redrawn.
- **Merge:** a versioned art pack. Code, testing and build always assemble the game with the latest one; the
  framework loads `art/<id>.webp.b64` (painted) or `art/<id>.svg` (drawn) at runtime and falls back to simple
  shapes for anything missing. Painted tiles repeat every 4 tiles instead of 2, and textures use mipmaps.

Lighting in the game: a sun from the top left shades normal-mapped sprites by day; at night the player's light
casts shadows from walls, and props named like lamps, lanterns or fires glow. A screen layer under the HUD adds
the level's fog (anchored to the world), weather particles, colour grade and vignette.

**Repaint one asset:** hover any asset in the Art tab and press Repaint, optionally saying what should change
(`POST /projects/{id}/art/{asset_id}/repaint`). It runs as a ready-planned change request: queued, checked by
Godot, versioned and undoable. While the day's free images are used up it is refused rather than replacing
painted art with a drawing.

### Autopilot (`app/services/autopilot_service.py`)

`POST /projects/{id}/autopilot` (or "Build the whole game automatically" when creating a game, or "Finish
automatically" on its page) runs every missing step by itself, each starting when the one before finishes:
design document → world & characters → code → art → play-test → release build. A failed step is retried once;
a second failure stops the autopilot with the reason (press it again to continue from there).
`POST .../autopilot/stop` stops it; `GET .../autopilot` reports progress. A new game takes about 12 minutes.

The 3D side needs nothing either: the free 3D library downloads itself in the background on first start, the
art step's Casting Agent and Set Dresser pick a model for every character and prop, game screenshots are taken
in a small window (the 3D view can't render headless), and the Stage Critic reviews them; what it flags goes
back to the casting and dressing agents in the same run. Change requests reach it as the `art.stage` target.

### The 2.5D stage (`app/agents/code/stage.py`, `core/stage.gd`)

With the free 3D library in `tools/assets` (all CC0: Quaternius' Ultimate Animated Character Pack from
OpenGameArt, and Kenney's city commercial/roads/suburban, survival and car kits), games are drawn as a 3D world
seen from an angled camera. The game still plays out in 2D (physics, agent scripts, rules, play-tests and Godot
checks are unchanged); the stage mirrors it every frame:
- **Characters** are rigged models with real animations (idle, walk, punch, shoot, take a hit, die). Casting
  picks a model from each character's description (zombies alternate male/female; types sharing a model are
  tinted and sized apart), and models are loaded at runtime (FBX/glTF), so no editor import step is needed.
- **The world**: painted ground textures with normal maps on 3D planes, building walls as low cut-away walls
  (the camera always sees over them), props at real-world sizes, props
  dressed with matching kit models (flat ones skipped; lamps and fires light up at night), and a ring of city
  buildings around the level.
- **Light**: sun with shadows, ambient occlusion, glow, depth fog from the level's atmosphere, a flashlight with
  shadows at night, glowing markers and pickups. The 2D layer on top keeps the HUD, guide, rain and vignette.
- Mouse aiming goes through the 3D camera onto the ground. The binary models are copied into the game folder,
  the download zip and the release by `write_project`/the packagers (they never go into the database).

Camera and movement are directed too: the art step's **Animation Director** sets the camera (angle, distance,
field of view, aim lead, follow) and, for every character, which clip plays for each action, walk and action
speed, and size (zombies shamble, bosses are bigger). Change requests edit them as `art.camera` and
`art.animation` ("a closer, lower camera", "the boss twice as big"). The player faces where they walk and turns
to their aim to attack or shoot.

Player code can call `jump(height_tiles, duration, dodge)`: an arc in the air (attacks miss while airborne),
shown in both views (the 3D model rises with a crouch-and-stretch, its shadow stays on the ground). Walls that
stand between the camera and the player fade out, so the player is never hidden.

**Trailers**: the release step records a ~40 s gameplay trailer (the play-test bot plays with the full look on,
Godot's movie maker records it, ffmpeg makes an MP4); it shows on the Release tab
(`GET /projects/{id}/build/trailer`).

`GAME_VIEW=2d` keeps the painted 2D look.

Animation: characters are single images, so a shader animates them like paper dolls: the two legs swing and
lift in turn (split at the gap between the legs, measured from each image), the body bobs, sways and leans,
and idles breathe. Attacks lunge, hits knock back, and dead enemies topple and fade.

Collisions: buildings get walls with a doorway in each side (and an opening wherever something is placed on
a wall), big props (cars, crates...) block movement at their base, and NPCs are solid. Enemies find their way
around all of it on a path grid; the play-test bot plans on the same obstacles.

Guidance: each level opens with a briefing (story, goals, controls with the real keys; F1 shows it again), and
a yellow arrow plus a "Next: ... · 30 m" line point to the next goal: objective markers, then people to talk
to, items the goals mention, enemies a goal asks to defeat, and the exit once every goal is done.

The framework draws: tiled ground and zones, depth-sorted upright sprites with shadows, walk bob, hit flashes,
particles, screen shake, scattered props, day/night lighting with the player's light, and a HUD with bars.
Set `ART_SCREENSHOTS=false` to never open a Godot window.

### Change requests (`app/agents/change`)

Everything is editable. Describe a change in plain words on the project page (`POST /projects/{id}/changes`):

1. **Plan:** the Change Router reads the request against a map of every part of the game and its owner,
   and writes one task per part, each with an action:

   | Target | What it is | Actions |
   | --- | --- | --- |
   | `project` | name, description, genre, engine, platform | edit |
   | `gdd.concept`, `gdd.<section>` | the design document | edit |
   | `world.plan` | world structure, navigation, level outlines | edit |
   | `world.level:<id>` | a level | create / edit / delete |
   | `char.player` | the player character | edit |
   | `char.enemy:<id>`, `char.npc:<id>` | enemies and NPCs | create / edit / delete |
   | `code.player`, `code.rules`, `code.enemy:<id>` | scripts | edit (enemy scripts: create / delete too) |
   | `art.direction` | the art style; redraws every asset | edit |
   | `art.<asset_id>` | one drawing (tile, character, item, prop) | create / edit / delete |
   | `release.store_page` | the store page text | edit |

   Only a request too vague to act on comes back as a question.
2. **Approve:** nothing changes until you apply the plan (`POST .../changes/{change_id}/apply`).
3. **Apply:** owners create, revise or remove their part, layer by layer (project → design → world plan →
   characters → levels → code → art → store page), with the same prompts and checks they used to make it.
   Code keeps the game consistent around them: deleted enemies and NPCs lose their placements, scripts and
   art; exits into a deleted level lead on to the next one; a new last level gets the old ending's exit;
   new enemies get scripts and new things get art. Godot checks the result (with the usual fix loop), the
   contact sheet and screenshots are redrawn, and only a passing game is saved, as new document versions.
4. **Queue:** while any run is busy, new plans and applies wait (status `queued`) and start one after
   another as runs finish.
5. **Stale plans:** a plan made before the game changed is planned again against the current game and
   then applied automatically.
6. **Undo any change:** `POST .../changes/{change_id}/undo`. The latest change is restored exactly (its
   documents and project settings come back as new versions). An older one is reversed by a new change
   (`revert_of`) that the router plans against the game as it is now, so later changes stay; once applied,
   the original is marked `reverted`.
#   K r e a t o r  
 