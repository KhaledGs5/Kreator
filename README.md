# Kreator

**One sentence in. A playable 3D game out.**

Kreator is an AI game studio. You describe a game in plain words, and a team of small, specialised AI agents
designs it, writes the code, paints the art, casts animated 3D models, play-tests every level and packages a
Windows build, with no clicks in between. Then you change anything you like, again in plain words.

It runs entirely on free tiers: Groq and Gemini for the agents, Cloudflare Workers AI for painting, CC0 3D
assets, and the Godot 4 engine. API cost: $0.

![Kreator: one sentence in, a playable 3D game out](docs/images/kreator-linkedin.png)

## What it does

- **Builds a whole game from one idea.** Design document, three connected levels, characters, Godot code, art,
  3D casting, play-testing and a release build, each step a team of agents, about 12 minutes on autopilot.
- **Checks its own work.** Godot runs every build headless; engine errors go back to the agent that wrote the
  file. A bot plays every level and balancing fixes are kept only if the bot does better. Critics with vision
  look at real screenshots and send fixes back to the artist responsible.
- **Real 2.5D games.** The game plays out in 2D (physics, scripts, rules) and is shown as a 3D world: rigged
  characters with real animations, animals, weapons, sun and shadows, fog and weather, day and night.
- **Change anything in plain words.** "Give Mowgli a bow so he can shoot animals from far away." A router
  splits the request into tasks for the agents that own each part, shows you the plan, and applies it only when
  you approve. Godot re-checks the game, every change is versioned, and any change can be undone.

<p align="center">
  <img src="docs/images/mowgli-bow-hunt.png" width="49%" alt="Mowgli's Hunt: shooting a jackal from far away">
  <img src="docs/images/kreator-home.png" width="49%" alt="The Kreator studio">
</p>

## How it works

```
Idea ─► Design doc ─► World & characters ─► Code ─► Art + 3D ─► Play-test ─► Release
          agents           agents           agents    agents       bot          build
                                              │          │           │
                                           Godot      vision      balance
                                           checks     critic       fixes
```

| Step | Agents | Output |
| --- | --- | --- |
| Design | Concept agent, 5 section writers, critic | Game design document |
| World | World Architect, Level Designers, Character Lead, Player/Enemy/NPC designers | Levels (tile grids), characters, abilities |
| Code | Player, Enemy and Rules programmers + Godot fix loop | A Godot 4 project on a fixed framework |
| Art | Art Director, painters (Cloudflare FLUX), Casting Agent, Set Dresser, Animation Director, Atmosphere Director, Stage Critic | Painted textures, 3D models per character and prop, camera, animations, weather |
| Play-test | Play-test bot, Testing agent | Per-level report, balancing fixes |
| Release | Game Builder | Store page, trailer, portable Windows build |
| Changes | Change Router + the owning agents | A plan per request, applied, checked, undoable |

Every step is stored as versioned documents in PostgreSQL and shown live in the studio. Details of each
workflow are in [docs/architecture.md](docs/architecture.md).

![A game's page in the studio: pipeline, change requests, agent team and release](docs/images/kreator-studio.png)

## Tech stack

- **Backend:** Python, FastAPI, SQLAlchemy, Alembic, PostgreSQL, Pydantic
- **Frontend:** React, TypeScript, Vite
- **Engine:** Godot 4 (games are checked, play-tested, recorded and packaged by the engine itself)
- **AI:** Groq and Gemini (text and vision, free tiers), Cloudflare Workers AI FLUX.1 schnell (painting),
  `rembg` (background removal)
- **Assets:** CC0 packs by Quaternius and Kenney, downloaded automatically

## Getting started

### Requirements

- Python 3.12, Node.js 20+, PostgreSQL
- [Godot 4](https://godotengine.org/download) (Windows: put `Godot_v4.x-stable_win64.exe` and
  `Godot_v4.x-stable_win64_console.exe` in `tools/godot/`, or set `GODOT_PATH`)
- A free API key from [Groq](https://console.groq.com) and/or [Google AI Studio](https://aistudio.google.com)
- Optional, for painted art: a free [Cloudflare](https://dash.cloudflare.com) account (Workers AI)

### Backend

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

copy .env.example .env        # then fill in DATABASE_URL and your API keys
python -m scripts.create_db   # creates the 'kreator' database
alembic upgrade head          # creates the tables
uvicorn app.main:app --reload
```

- API: http://127.0.0.1:8000, interactive docs at http://127.0.0.1:8000/docs
- On first start the backend downloads the free 3D library (CC0 models, about 70 MB) into `tools/assets`
  in the background.

### Frontend

```powershell
cd frontend
npm install
npm run dev        # http://localhost:5173 (proxies /api to the backend on port 8000)
```

### Make a game

1. Open http://localhost:5173 and press **New game**.
2. Describe the game, leave **Build the whole game automatically** on, and press **Create**.
3. Watch the agents work. When it's done, press **Play** to open it in Godot, or download the Windows build.
4. Under **Change your game**, describe any change, check the plan, and apply it.

## Tests

```powershell
cd backend
pytest
```

The suite covers the agents' checks, the change router and pipeline, game assembly, and real Godot runs of
generated projects (skipped when Godot isn't installed).

## Project structure

```
backend/
  app/
    agents/       # the agent teams: gdd, design, code, art, testing, build, change
      code/templates/godot/   # the fixed Godot framework every game is built on
    llm/          # free-model router (fallback, cooldowns, JSON validation and repair)
    api/routes/   # FastAPI endpoints
    services/     # runs, autopilot, change requests
    models/       # SQLAlchemy models
  alembic/        # database migrations
  tests/
frontend/src/     # the studio (React)
docs/             # architecture notes and README images
```

Not in the repository: `tools/` (Godot and the 3D library), `generated/` (games Kreator makes),
`showcase/` (demo videos and posts) and `backend/.env` (your keys).

## Credits

3D models: [Quaternius](https://quaternius.com) (Ultimate Animated Character Pack, animal packs) and
[Kenney](https://kenney.nl) (city, survival and car kits), all CC0. Engine: [Godot](https://godotengine.org).
