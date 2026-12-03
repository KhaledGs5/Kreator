import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import session as db_session
from app.db.base import Base
from app.db.session import get_db
from app.main import app

# Tests run against an in-memory SQLite database so they don't need PostgreSQL.
engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture(autouse=True)
def no_windows(monkeypatch):
    """Tests never open Godot windows for screenshots."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "art_screenshots", False)
    # ...and never call the real image model: tests that paint use a fake painter.
    monkeypatch.setattr(settings, "art_mode", "vector")
    # ...and build 2D games unless a test asks for the 2.5D stage (it copies 3D models into each run).
    monkeypatch.setattr(settings, "game_view", "2d")


@pytest.fixture
def client(monkeypatch):
    Base.metadata.create_all(engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    # Background agent pipelines open their own sessions.
    monkeypatch.setattr(db_session, "SessionLocal", TestingSessionLocal)
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
