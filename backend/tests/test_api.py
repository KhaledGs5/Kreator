import uuid

PAYLOAD = {
    "name": "Zombie Survival",
    "description": "A survival game in a zombie-infested city.",
    "genre": "survival",
    "game_engine": "godot",
    "platform": "desktop",
}


def test_health(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_create_project(client):
    response = client.post("/api/v1/projects", json=PAYLOAD)
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Zombie Survival"
    assert body["status"] == "created"
    assert uuid.UUID(body["id"])
    assert body["created_at"]


def test_create_project_rejects_invalid_engine(client):
    response = client.post("/api/v1/projects", json={**PAYLOAD, "game_engine": "gamemaker"})
    assert response.status_code == 422


def test_project_is_persisted(client):
    created = client.post("/api/v1/projects", json=PAYLOAD).json()

    response = client.get(f"/api/v1/projects/{created['id']}")
    assert response.status_code == 200
    assert response.json()["name"] == "Zombie Survival"

    listing = client.get("/api/v1/projects").json()
    assert listing["total"] == 1
    assert listing["items"][0]["id"] == created["id"]


def test_update_project(client):
    created = client.post("/api/v1/projects", json=PAYLOAD).json()
    response = client.patch(
        f"/api/v1/projects/{created['id']}", json={"name": "Zombie Nights"}
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Zombie Nights"
    assert response.json()["genre"] == "survival"


def test_delete_project(client):
    created = client.post("/api/v1/projects", json=PAYLOAD).json()
    assert client.delete(f"/api/v1/projects/{created['id']}").status_code == 204
    assert client.get(f"/api/v1/projects/{created['id']}").status_code == 404


def test_get_missing_project_returns_404(client):
    response = client.get(f"/api/v1/projects/{uuid.uuid4()}")
    assert response.status_code == 404
