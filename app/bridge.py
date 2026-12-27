"""Authenticated local command bridge for Automate. Never expose this API publicly without TLS."""
from __future__ import annotations
import os, sqlite3, time, uuid
from pathlib import Path
from typing import Literal, Any
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/bridge", tags=["Android command bridge"])
DB_PATH = Path(os.getenv("VIRDA_DB", str(Path(__file__).resolve().parent.parent / "virda.db")))
ALLOWED = {"notify", "open_url", "launch_app", "device_info"}

def _db():
    con = sqlite3.connect(DB_PATH); con.row_factory = sqlite3.Row
    return con

def init_bridge_db():
    with _db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS bridge_commands(
            id TEXT PRIMARY KEY, action TEXT NOT NULL, payload TEXT NOT NULL,
            status TEXT NOT NULL, result TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL, updated_at REAL NOT NULL)""")

def _auth(authorization: str | None):
    expected = os.getenv("VIRDA_BRIDGE_TOKEN", "").strip()
    if len(expected) < 32:
        raise HTTPException(503, "Мост не настроен: задайте VIRDA_BRIDGE_TOKEN в .env")
    if authorization != f"Bearer {expected}":
        raise HTTPException(401, "Неверный токен моста")

class CommandIn(BaseModel):
    action: Literal["notify", "open_url", "launch_app", "device_info"]
    payload: dict[str, Any] = Field(default_factory=dict)

class ResultIn(BaseModel):
    status: Literal["completed", "failed"]
    result: str = Field(default="", max_length=4000)

@router.post("/commands")
def enqueue_command(body: CommandIn, authorization: str | None = Header(default=None)):
    _auth(authorization)
    # Strictly validate the fields Automate may act on.
    p = body.payload
    if body.action == "notify" and not (isinstance(p.get("title"), str) and isinstance(p.get("text"), str)):
        raise HTTPException(400, "Для notify нужны строковые title и text")
    if body.action == "open_url":
        url = p.get("url", "")
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            raise HTTPException(400, "Разрешены только HTTP(S) URL")
    if body.action == "launch_app":
        package = p.get("package", "")
        if not isinstance(package, str) or not package or len(package) > 160:
            raise HTTPException(400, "Нужен package приложения")
    command_id = str(uuid.uuid4()); now = time.time()
    import json
    with _db() as con:
        con.execute("INSERT INTO bridge_commands(id,action,payload,status,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                    (command_id, body.action, json.dumps(p, ensure_ascii=False), "queued", now, now))
    return {"id": command_id, "status": "queued", "action": body.action}

@router.get("/next")
def next_command(authorization: str | None = Header(default=None)):
    _auth(authorization)
    import json
    with _db() as con:
        row = con.execute("SELECT * FROM bridge_commands WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
        if not row: return {"command": None}
        changed = con.execute("UPDATE bridge_commands SET status='running',updated_at=? WHERE id=? AND status='queued'", (time.time(), row['id']))
        if changed.rowcount != 1: return {"command": None}
    return {"command": {"id": row['id'], "action": row['action'], "payload": json.loads(row['payload'])}}

@router.post("/commands/{command_id}/result")
def command_result(command_id: str, body: ResultIn, authorization: str | None = Header(default=None)):
    _auth(authorization)
    with _db() as con:
        cur = con.execute("UPDATE bridge_commands SET status=?,result=?,updated_at=? WHERE id=? AND status='running'",
                          (body.status, body.result, time.time(), command_id))
        if cur.rowcount != 1: raise HTTPException(404, "Активная команда не найдена")
    return {"id": command_id, "status": body.status}

@router.get("/commands/{command_id}")
def command_status(command_id: str, authorization: str | None = Header(default=None)):
    _auth(authorization)
    with _db() as con:
        row = con.execute("SELECT id,action,status,result,created_at,updated_at FROM bridge_commands WHERE id=?", (command_id,)).fetchone()
    if not row: raise HTTPException(404, "Команда не найдена")
    return dict(row)
