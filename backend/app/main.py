import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import changes, generation, health, projects
from app.core.config import settings
from app.services import autopilot_service, change_service  # noqa: F401  (register after-run hooks)

# Show agent and model-router activity (fallbacks, retries) in the server log.
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

app = FastAPI(
    title=settings.app_name,
    description=settings.app_description,
    version=settings.app_version,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router, prefix=settings.api_v1_prefix, tags=["Health"])
app.include_router(projects.router, prefix=settings.api_v1_prefix, tags=["Projects"])
app.include_router(generation.router, prefix=settings.api_v1_prefix, tags=["Generation"])
app.include_router(changes.router, prefix=settings.api_v1_prefix, tags=["Changes"])


@app.get("/")
async def root():
    return {
        "message": f"Welcome to {settings.app_name}",
        "docs": "/docs",
    }


@app.on_event("startup")
def install_3d_library() -> None:
    """Fetch the free 3D models in the background the first time (games use the 2D look meanwhile)."""
    if settings.game_view.lower() == "2d":
        return
    import threading

    from app.agents.code.stage import ensure_library

    threading.Thread(target=ensure_library, daemon=True).start()
