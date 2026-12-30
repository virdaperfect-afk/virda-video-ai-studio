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


def test_bridge_reclaims_expired_lease(client, monkeypatch):
    clock = {"now": 1_000.0}
    monkeypatch.setattr(bridge.time, "time", lambda: clock["now"])

    queued = client.post("/api/bridge/commands", headers=headers(), json={
        "action": "device_info", "payload": {}
    })
    command_id = queued.json()["id"]

    first = client.get("/api/bridge/next", headers=headers()).json()["command"]
    assert first["id"] == command_id
    assert first["attempt"] == 1

    # Simulate Automate stopping before it reports a result.
    clock["now"] += bridge.LEASE_SECONDS + 1
    second = client.get("/api/bridge/next", headers=headers()).json()["command"]
    assert second["id"] == command_id
    assert second["attempt"] == 2

    status = client.get(f"/api/bridge/commands/{command_id}", headers=headers()).json()
    assert status["status"] == "running"
    assert status["attempts"] == 2


def test_bridge_expires_commands_older_than_queue_limit(client, monkeypatch):
    clock = {"now": 2_000.0}
    monkeypatch.setattr(bridge.time, "time", lambda: clock["now"])

    queued = client.post("/api/bridge/commands", headers=headers(), json={
        "action": "device_info", "payload": {}
    })
    command_id = queued.json()["id"]

    clock["now"] += bridge.MAX_QUEUE_AGE_SECONDS + 1
    assert client.get("/api/bridge/next", headers=headers()).json()["command"] is None

    status = client.get(f"/api/bridge/commands/{command_id}", headers=headers()).json()
    assert status["status"] == "expired"
    assert status["result"] == "Истёк срок ожидания"
