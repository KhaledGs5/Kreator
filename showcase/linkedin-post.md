I typed one sentence. Twelve minutes later I had a playable 3D game.

For the past weeks I've been building Kreator, an AI game studio where a team of small, specialised agents works together, each owning one part of the game.

The only input for the game in the video: "A night security guard at a hospital has to survive until morning when the dead in the morgue wake up." From there, with no clicks in between:

🎲 Designers write the game design document, levels and characters
💻 Programmers write the game code, and the Godot engine runs and checks every build
🎨 An art team paints textures, casts animated 3D models, sets the camera, lighting and weather
👀 Critics with vision look at real screenshots and send fixes back to the agent responsible
🤖 A bot play-tests every level, then the game is packaged, with a trailer recorded automatically

The part I'm proudest of: you can change anything in plain words. "Make the camera more cinematic, the zombies slower and the boss twice as big." A router sends each part of the request only to the agents that own it, Godot re-checks the game, and every change can be undone.

It runs entirely on free tiers: Groq and Gemini for the agents, Cloudflare for image generation, and CC0 3D assets. Total API cost: $0.

Stack: Python (FastAPI), React + TypeScript, PostgreSQL, Godot 4.

Small models on free APIs can build surprisingly complete things when you split the work into small, checkable pieces and let them review each other.

What game would you ask it to make? 👇

#AI #GameDev #AIAgents #Godot #LLM #BuildInPublic
