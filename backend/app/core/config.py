from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Kreator AI"
    app_description: str = "Agentic AI Game Creation Studio"
    app_version: str = "0.1.0"
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = ["http://localhost:5173"]

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/kreator"
    database_echo: bool = False

    # Free-tier LLM providers. Any provider without a key is skipped by the router.
    groq_api_key: str = ""
    gemini_api_key: str = ""
    openrouter_api_key: str = ""

    # Image model for painted art (Cloudflare Workers AI, FLUX.1 schnell; 10k free neurons a day).
    # Without these, artists draw SVG. ART_MODE: auto (paint when configured), paint, or vector.
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    art_mode: str = "auto"
    # Painted options per character; a vision critic keeps the best (each option is one more image).
    art_candidates: int = 2
    # "2.5d": draw games as a 3D world with animated models when the free 3D library is in tools/assets;
    # "2d": always the painted 2D look.
    game_view: str = "2.5d"

    # Godot binary used to check generated projects. Empty: look in tools/godot, then PATH.
    godot_path: str = ""
    # The art workflow screenshots the game, which opens a Godot window for a few seconds.
    art_screenshots: bool = True

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
