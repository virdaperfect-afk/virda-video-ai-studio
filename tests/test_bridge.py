import pytest
from fastapi.testclient import TestClient
import app.bridge as bridge
import app.main as main

TOKEN = "test-virda-bridge-token-that-is-long-enough-123"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "bridge-test.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(bridge, "DB_PATH", db_path)
    monkeypatch.setenv("VIRDA_BRIDGE_TOKEN", TOKEN)
    with TestClient(main.app) as test_client:
        yield test_client


def headers():
    return {"Authorization": f"Bearer {TOKEN}"}


def test_bridge_rejects_missing_or_invalid_token(client):
    assert client.get("/api/bridge/next").status_code == 401
    assert client.get("/api/bridge/next", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_bridge_command_lifecycle(client):
    queued = client.post("/api/bridge/commands", headers=headers(), json={
        "action": "notify", "payload": {"title": "Virda", "text": "Тест"}
    })
    assert queued.status_code == 200
    command_id = queued.json()["id"]

    claimed = client.get("/api/bridge/next", headers=headers()).json()["command"]
    assert claimed["id"] == command_id
    assert claimed["action"] == "notify"
    assert claimed["attempt"] == 1
    assert client.get("/api/bridge/next", headers=headers()).json()["command"] is None

    result = client.post(f"/api/bridge/commands/{command_id}/result", headers=headers(),
                         json={"status": "completed", "result": "Уведомление показано"})
    assert result.status_code == 200
    status = client.get(f"/api/bridge/commands/{command_id}", headers=headers()).json()
    assert status["status"] == "completed"
    assert status["result"] == "Уведомление показано"
    assert status["attempts"] == 1


def test_bridge_validates_action_payload(client):
    bad_url = client.post("/api/bridge/commands", headers=headers(),
                          json={"action": "open_url", "payload": {"url": "javascript:alert(1)"}})
    assert bad_url.status_code == 400
    bad_package = client.post("/api/bridge/commands", headers=headers(),
                              json={"action": "launch_app", "payload": {"package": "not a package"}})
    assert bad_package.status_code == 400


def test_bridge_status_counts(client):
    response = client.get("/api/bridge/status", headers=headers())
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["queued"] == 0
