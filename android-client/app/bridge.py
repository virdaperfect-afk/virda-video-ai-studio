"""Authenticated local command bridge for Automate.

Keep this service bound to loopback. Remote control must use a separate TLS relay.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import contextmanager
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/bridge", tags=["Android command bridge"])
DB_PATH = Path(os.getenv("VIRDA_DB", str(Path(__file__).resolve().parent.parent / "virda.db")))
LEASE_SECONDS = 120
MAX_QUEUE_AGE_SECONDS = 24 * 60 * 60
ALLOWED = {"notify", "open_url", "launch_app", "device_info"}


@contextmanager
def _db():
    """Yield a short-lived SQLite connection and always release its file handle."""
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init_bridge_db():
    with _db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS bridge_commands(
            id TEXT PRIMARY KEY, action TEXT NOT NULL, payload TEXT NOT NULL,
            status TEXT NOT NULL, result TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL, updated_at REAL NOT NULL)""")
        columns = {row["name"] for row in con.execute("PRAGMA table_info(bridge_commands)")}
        if "attempts" not in columns:
            con.execute("ALTER TABLE bridge_commands ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0")
        if "lease_until" not in columns:
            con.execute("ALTER TABLE bridge_commands ADD COLUMN lease_until REAL NOT NULL DEFAULT 0")
        con.execute("CREATE INDEX IF NOT EXISTS idx_bridge_queue ON bridge_commands(status, created_at)")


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
    p = body.payload
    if body.action == "notify":
        if not (isinstance(p.get("title"), str) and isinstance(p.get("text"), str)):
            raise HTTPException(400, "Для notify нужны строковые title и text")
        if len(p["title"]) > 120 or len(p["text"]) > 1000:
            raise HTTPException(400, "Слишком длинный текст уведомления")
    elif body.action == "open_url":
        url = p.get("url", "")
        if not isinstance(url, str) or not re.fullmatch(r"https?://[^\s]{1,1900}", url, re.I):
            raise HTTPException(400, "Разрешены только корректные HTTP(S) URL")
    elif body.action == "launch_app":
        package = p.get("package", "")
        if not isinstance(package, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+", package):
            raise HTTPException(400, "Нужен корректный Android package name")
    elif body.action == "device_info" and p:
        raise HTTPException(400, "device_info не принимает payload")
    command_id, now = str(uuid.uuid4()), time.time()
    with _db() as con:
        con.execute("""INSERT INTO bridge_commands
            (id,action,payload,status,created_at,updated_at,attempts,lease_until)
            VALUES(?,?,?,?,?,?,0,0)""",
            (command_id, body.action, json.dumps(p, ensure_ascii=False), "queued", now, now))
    return {"id": command_id, "status": "queued", "action": body.action}


@router.get("/next")
def next_command(authorization: str | None = Header(default=None)):
    _auth(authorization)
    now = time.time()
    with _db() as con:
        con.execute("BEGIN IMMEDIATE")
        # A flow restart must not strand a command forever.
        con.execute("""UPDATE bridge_commands SET status='queued', lease_until=0, updated_at=?
            WHERE status='running' AND lease_until>0 AND lease_until<?""", (now, now))
        con.execute("UPDATE bridge_commands SET status='expired', result='Истёк срок ожидания', updated_at=? WHERE status='queued' AND created_at<?",
                    (now, now - MAX_QUEUE_AGE_SECONDS))
        row = con.execute("""SELECT * FROM bridge_commands WHERE status='queued'
            ORDER BY created_at LIMIT 1""").fetchone()
        if row is None:
            return {"command": None}
        cur = con.execute("""UPDATE bridge_commands SET status='running', attempts=attempts+1,
            lease_until=?, updated_at=? WHERE id=? AND status='queued'""",
            (now + LEASE_SECONDS, now, row["id"]))
        if cur.rowcount != 1:
            return {"command": None}
    return {"command": {"id": row["id"], "action": row["action"],
                        "payload": json.loads(row["payload"]), "attempt": row["attempts"] + 1}}


@router.post("/commands/{command_id}/result")
def command_result(command_id: str, body: ResultIn,
                   authorization: str | None = Header(default=None)):
    _auth(authorization)
    now = time.time()
    with _db() as con:
        cur = con.execute("""UPDATE bridge_commands SET status=?,result=?,updated_at=?,lease_until=0
            WHERE id=? AND status='running'""",
            (body.status, body.result, now, command_id))
        if cur.rowcount != 1:
            raise HTTPException(404, "Активная команда не найдена или уже завершена")
    return {"id": command_id, "status": body.status}


@router.get("/commands/{command_id}")
def command_status(command_id: str, authorization: str | None = Header(default=None)):
    _auth(authorization)
    with _db() as con:
        row = con.execute("""SELECT id,action,status,result,attempts,created_at,updated_at
            FROM bridge_commands WHERE id=?""", (command_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Команда не найдена")
    return dict(row)


@router.get("/status")
def bridge_status(authorization: str | None = Header(default=None)):
    _auth(authorization)
    with _db() as con:
        counts = {row["status"]: row["n"] for row in con.execute(
            "SELECT status,COUNT(*) n FROM bridge_commands GROUP BY status")}
    return {"status": "ok", "queued": counts.get("queued", 0),
            "running": counts.get("running", 0), "completed": counts.get("completed", 0),
            "failed": counts.get("failed", 0), "expired": counts.get("expired", 0)}
