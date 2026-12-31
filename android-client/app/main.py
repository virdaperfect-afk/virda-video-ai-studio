from __future__ import annotations
import asyncio, json, os, sqlite3, time, uuid
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
import httpx
from urllib.parse import urlsplit
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from app.bridge import router as bridge_router, init_bridge_db

BASE = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("VIRDA_DB", str(BASE.parent / "virda.db")))
@asynccontextmanager
async def lifespan(app: FastAPI):
    global _director_task
    init_db()
    init_bridge_db()
    _director_task = asyncio.create_task(director_worker())
    try:
        yield
    finally:
        if _director_task:
            _director_task.cancel()
            try:
                await _director_task
            except asyncio.CancelledError:
                pass
            _director_task = None


app = FastAPI(title="Virda Video AI Studio", version="0.7.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
app.include_router(bridge_router)

@contextmanager
def db():
    """Yield a short-lived SQLite connection with FK enforcement and guaranteed close."""
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,title TEXT NOT NULL,description TEXT DEFAULT '',created_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS shots(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,title TEXT NOT NULL,prompt TEXT NOT NULL,duration INTEGER NOT NULL DEFAULT 5,aspect_ratio TEXT NOT NULL DEFAULT '16:9',subtitle TEXT NOT NULL DEFAULT '',transition TEXT NOT NULL DEFAULT 'cut',position INTEGER NOT NULL DEFAULT 0,workflow TEXT DEFAULT '',prompt_node_id TEXT DEFAULT '6',prompt_input_key TEXT DEFAULT 'text',created_at REAL NOT NULL,FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,shot_id TEXT NOT NULL,prompt_id TEXT,status TEXT NOT NULL,message TEXT DEFAULT '',outputs TEXT DEFAULT '[]',created_at REAL NOT NULL,updated_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS production_runs(
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL, status TEXT NOT NULL,
            created_at REAL NOT NULL, updated_at REAL NOT NULL,
            FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS production_tasks(
            id TEXT PRIMARY KEY, run_id TEXT NOT NULL, shot_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 2, prompt_id TEXT DEFAULT '',
            outputs TEXT DEFAULT '[]', error TEXT DEFAULT '',
            created_at REAL NOT NULL, updated_at REAL NOT NULL,
            started_at REAL NOT NULL DEFAULT 0,
            FOREIGN KEY(run_id) REFERENCES production_runs(id) ON DELETE CASCADE,
            FOREIGN KEY(shot_id) REFERENCES shots(id) ON DELETE CASCADE
        );
        """)
        shot_columns = {row['name'] for row in con.execute('PRAGMA table_info(shots)')}
        if 'subtitle' not in shot_columns:
            con.execute("ALTER TABLE shots ADD COLUMN subtitle TEXT NOT NULL DEFAULT ''")
        if 'transition' not in shot_columns:
            con.execute("ALTER TABLE shots ADD COLUMN transition TEXT NOT NULL DEFAULT 'cut'")
        if 'position' not in shot_columns:
            con.execute("ALTER TABLE shots ADD COLUMN position INTEGER NOT NULL DEFAULT 0")
            for project in con.execute("SELECT id FROM projects").fetchall():
                rows = con.execute("SELECT id FROM shots WHERE project_id=? ORDER BY created_at,id", (project['id'],)).fetchall()
                for index, row in enumerate(rows):
                    con.execute("UPDATE shots SET position=? WHERE id=?", (index, row['id']))
        task_columns = {row['name'] for row in con.execute('PRAGMA table_info(production_tasks)')}
        if "started_at" not in task_columns:
            con.execute("ALTER TABLE production_tasks ADD COLUMN started_at REAL NOT NULL DEFAULT 0")
        if not con.execute("SELECT 1 FROM projects LIMIT 1").fetchone():
            pid = str(uuid.uuid4())
            con.execute("INSERT INTO projects VALUES(?,?,?,?)",(pid,"Мой первый фильм","Первый проект Virda Video AI",time.time()))
            con.execute("INSERT INTO shots(id,project_id,title,prompt,duration,aspect_ratio,created_at) VALUES(?,?,?,?,?,?,?)",(str(uuid.uuid4()),pid,"Первая сцена","Кинематографичный общий план горного озера на рассвете, туман, плавное движение камеры",5,"16:9",time.time()))

_director_task: asyncio.Task | None = None
PRODUCTION_OUTPUT_MAX_BYTES = 200 * 1024 * 1024
DIRECTOR_TASK_TIMEOUT_SECONDS = max(60, int(os.getenv("VIRDA_DIRECTOR_TIMEOUT_SECONDS", "1800")))


def _comfy_terminal_error(history: dict) -> str | None:
    status = history.get("status") if isinstance(history, dict) else None
    if not isinstance(status, dict):
        return None
    status_name = str(status.get("status_str", "")).lower()
    messages = status.get("messages", [])
    failed = status_name in {"error", "failed", "failure"}
    if status.get("completed") is True and not history.get("outputs"):
        failed = True
    if not failed:
        return None
    detail = json.dumps(messages, ensure_ascii=False) if messages else (
        status_name or "ComfyUI завершил задачу без выходных файлов")
    return detail[:900]


def normalize_local_llm_url(value: str) -> str:
    raw = value.strip().rstrip("/")
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Некорректный порт локальной модели") from exc
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}
            or parsed.username is not None or parsed.password is not None
            or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
        raise ValueError("Разрешён только локальный HTTP-адрес localhost или 127.0.0.1 без пути и параметров")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Порт должен быть в диапазоне 1–65535")
    host = parsed.hostname.lower()
    return f"http://{host}:{port}" if port is not None else f"http://{host}"

async def director_worker():
    """Persistent, sequential production worker. GPU availability is external."""
    while True:
        try:
            await director_tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            # Keep the service alive; task-level errors are stored by director_tick.
            pass
        await asyncio.sleep(8)

async def director_tick():
    with db() as con:
        task = con.execute("""SELECT t.*,s.prompt,s.workflow,s.prompt_node_id,s.prompt_input_key
            FROM production_tasks t JOIN shots s ON s.id=t.shot_id
            WHERE t.status IN ('queued','running')
            ORDER BY s.position, t.created_at, t.id LIMIT 1""").fetchone()
    if not task:
        return
    now = time.time()
    if task["status"] == "running":
        started_at = task["started_at"] or task["created_at"]
        if now - started_at > DIRECTOR_TASK_TIMEOUT_SECONDS:
            with db() as con:
                con.execute("UPDATE production_tasks SET status='failed',error=?,updated_at=? WHERE id=?",
                            ("Истёк лимит времени ожидания ComfyUI", now, task["id"]))
            refresh_run(task["run_id"])
            return
    base,key=load_settings()
    if not base:
        return
    headers={"X-API-Key":key} if key else {}
    if task["status"] == "queued":
        if not task["workflow"]:
            with db() as con:
                con.execute("UPDATE production_tasks SET status='failed',error=?,updated_at=? WHERE id=?",
                            ("Для сцены не задан ComfyUI API workflow",time.time(),task["id"]))
            refresh_run(task["run_id"])
            return
        try:
            workflow=json.loads(task["workflow"])
            node=workflow.get(str(task["prompt_node_id"] or "6"))
            if not isinstance(node,dict) or task["prompt_input_key"] not in node.get("inputs",{}):
                raise ValueError("В workflow не найден указанный текстовый узел")
            node["inputs"][task["prompt_input_key"]]=task["prompt"]
            async with httpx.AsyncClient(timeout=45) as client:
                response=await client.post(f"{base}/prompt",json={"prompt":workflow},headers=headers)
                response.raise_for_status(); result=response.json()
            prompt_id=result.get("prompt_id")
            if not prompt_id: raise ValueError("ComfyUI не вернул prompt_id")
            with db() as con:
                submitted_at = time.time()
                con.execute("UPDATE production_tasks SET status='running',prompt_id=?,attempts=attempts+1,started_at=?,updated_at=? WHERE id=?",
                            (prompt_id, submitted_at, submitted_at, task["id"]))
        except Exception as exc:
            next_attempt=task["attempts"]+1
            retry=(not isinstance(exc,ValueError) and next_attempt < task["max_attempts"])
            next_status="queued" if retry else "failed"
            with db() as con:
                con.execute("UPDATE production_tasks SET status=?,error=?,attempts=?,updated_at=? WHERE id=?",
                            (next_status,str(exc)[:1000],next_attempt,time.time(),task["id"]))
            if not retry: refresh_run(task["run_id"])
        return
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response=await client.get(f"{base}/history/{task['prompt_id']}",headers=headers)
            response.raise_for_status(); history=response.json().get(task["prompt_id"],{})
        terminal_error = _comfy_terminal_error(history)
        if terminal_error:
            with db() as con:
                con.execute("UPDATE production_tasks SET status='failed',error=?,updated_at=? WHERE id=?",
                            (terminal_error, time.time(), task["id"]))
            refresh_run(task["run_id"])
            return
        outputs=[]
        for node_output in history.get("outputs",{}).values():
            for kind in ("videos","gifs","images"):
                outputs.extend(node_output.get(kind,[]))
        if outputs:
            with db() as con:
                con.execute("UPDATE production_tasks SET status='completed',outputs=?,error='',updated_at=? WHERE id=?",
                            (json.dumps(outputs),time.time(),task["id"]))
            refresh_run(task["run_id"])
    except Exception as exc:
        # A transient status-query error does not consume a generation attempt.
        with db() as con:
            con.execute("UPDATE production_tasks SET error=?,updated_at=? WHERE id=?",
                        (f"Проверка статуса: {str(exc)[:900]}",time.time(),task["id"]))

def refresh_run(run_id:str):
    with db() as con:
        counts={r["status"]:r["n"] for r in con.execute(
            "SELECT status,COUNT(*) n FROM production_tasks WHERE run_id=? GROUP BY status",(run_id,))}
        total=sum(counts.values())
        if total and counts.get("completed",0)==total: status="completed"
        elif counts.get("failed",0) and counts.get("completed",0)+counts.get("failed",0)==total: status="needs_attention"
        elif counts.get("running",0) or counts.get("completed",0): status="running"
        else: status="queued"
        con.execute("UPDATE production_runs SET status=?,updated_at=? WHERE id=?",(status,time.time(),run_id))

class ProjectIn(BaseModel):
    title: str = Field(min_length=1,max_length=120)
    description: str = ""
class ShotIn(BaseModel):
    title: str = Field(min_length=1,max_length=120)
    prompt: str = Field(min_length=3,max_length=10000)
    duration: int = Field(default=5,ge=1,le=60)
    aspect_ratio: str = "16:9"
    subtitle: str = Field(default="", max_length=500)
    transition: str = Field(default="cut", regex="^(cut|fade)$")
    workflow: str = ""
    prompt_node_id: str = "6"
    prompt_input_key: str = "text"
class ShotOrderIn(BaseModel):
    shot_ids: list[str] = Field(min_length=1, max_length=500)

class SettingsIn(BaseModel):
    comfy_url: str = ""
    comfy_api_key: str = ""
class BrainChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    system: str = Field(default="Ты Virda — локальный русскоязычный помощник по созданию фильмов. Отвечай конкретно и структурированно.", max_length=5000)
    temperature: float = Field(default=0.65, ge=0.0, le=1.5)
    max_tokens: int = Field(default=900, ge=64, le=2048)

class BrainPlanIn(BaseModel):
    idea: str = Field(min_length=5, max_length=8000)
    genre: str = Field(default="драма", max_length=80)
    duration_minutes: int = Field(default=3, ge=1, le=30)
    scene_count: int = Field(default=6, ge=2, le=20)

class GenerateIn(BaseModel):
    workflow: str = Field(min_length=2)
    prompt_node_id: str = "6"
    prompt_input_key: str = "text"
    prompt: str = Field(min_length=3,max_length=10000)

@app.get("/")
def index(): return FileResponse(BASE/"static"/"index.html")
@app.get("/manifest.webmanifest")
def manifest(): return FileResponse(BASE/"static"/"manifest.webmanifest",media_type="application/manifest+json")
@app.get("/sw.js")
def sw(): return FileResponse(BASE/"static"/"sw.js",media_type="application/javascript")
@app.get("/api/health")
def health(): return {"status":"ok","service":"Virda Video AI Studio","version":"0.7.0","mode":"android_offline_first","project_storage":"browser IndexedDB","video_engine":"not_installed","local_brain":"llama.cpp compatible endpoint; optional; loopback only","autonomous_director":"local planning queue"}

@app.get("/api/brain/status")
async def brain_status():
    """Check only the local on-device inference server; never falls back to cloud."""
    with db() as con:
        row = con.execute("SELECT value FROM settings WHERE key='local_llm_url'").fetchone()
    try:
        base = normalize_local_llm_url(row["value"] if row else "http://127.0.0.1:8080")
    except ValueError:
        return {"available": False, "runtime": "invalid_local_url", "cloud_fallback": False,
                "message": "Адрес локальной модели должен указывать только на localhost."}
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            response = await client.get(f"{base}/health")
            response.raise_for_status()
        return {"available": True, "runtime": "llama.cpp-compatible", "url": base, "cloud_fallback": False}
    except Exception:
        return {"available": False, "runtime": "not_running", "url": base, "cloud_fallback": False,
                "message": "Локальная модель не запущена. Запусти llama.cpp server с GGUF-моделью на этом Android-устройстве."}

async def _local_completion(payload: BrainChatIn, system_override: str | None = None):
    with db() as con:
        row = con.execute("SELECT value FROM settings WHERE key='local_llm_url'").fetchone()
    try:
        base = normalize_local_llm_url(row["value"] if row else "http://127.0.0.1:8080")
    except ValueError:
        raise HTTPException(503, "Некорректный адрес локальной модели. Разрешён только localhost.")
    body = {"messages": [{"role":"system","content":system_override or payload.system},
                         {"role":"user","content":payload.message}],
            "temperature": payload.temperature, "max_tokens": payload.max_tokens}
    try:
        async with httpx.AsyncClient(timeout=600) as client:
            response = await client.post(f"{base}/v1/chat/completions", json=body)
            response.raise_for_status()
            data = response.json()
        answer = data["choices"][0]["message"]["content"]
        return {"answer": answer, "model": data.get("model", "local GGUF"), "runtime": "local", "cloud_used": False}
    except httpx.ConnectError:
        raise HTTPException(503, "Локальная модель не запущена. Облачный fallback отключён.")
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
        raise HTTPException(502, f"Ошибка локального AI runtime: {str(exc)[:300]}")

@app.post("/api/brain/chat")
async def brain_chat(payload: BrainChatIn):
    return await _local_completion(payload)

def _extract_json_object(text: str) -> dict:
    """Parse a model response that may be wrapped in Markdown fences or prose."""
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1]
        if raw.rstrip().endswith("```"):
            raw = raw.rstrip()[:-3]
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Модель не вернула JSON-объект")
    value = json.loads(raw[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("Корень сценария должен быть JSON-объектом")
    return value


def _has_english_phrases(plan: dict) -> bool:
    """Detect obvious English phrase leakage in user-facing scenario fields."""
    import re
    values = [plan.get("title", ""), plan.get("logline", "")]
    for character in plan.get("characters", []):
        values.append(character.get("description", ""))
    for scene in plan.get("scenes", []):
        values.extend([scene.get("title", ""), scene.get("purpose", ""),
                       scene.get("visual_prompt", ""), scene.get("camera", ""), scene.get("sound", "")])
    pattern = re.compile(r"\b[A-Za-z]{3,}(?:[\s-]+[A-Za-z]{3,})+\b")
    return sum(bool(pattern.search(str(value))) for value in values) >= 2


def _clean_plan(data: dict, expected_scenes: int) -> dict:
    title = str(data.get("title") or "Без названия").strip()[:160]
    logline = str(data.get("logline") or data.get("summary") or "").strip()[:1200]
    raw_chars = data.get("characters") if isinstance(data.get("characters"), list) else []
    characters = []
    for item in raw_chars[:12]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "Персонаж").strip()[:100]
        desc = str(item.get("description") or item.get("appearance") or "").strip()[:1200]
        if desc:
            characters.append({"name": name, "description": desc})
    raw_scenes = data.get("scenes") if isinstance(data.get("scenes"), list) else []
    scenes = []
    for index, item in enumerate(raw_scenes[:expected_scenes], 1):
        if not isinstance(item, dict):
            continue
        scene_title = str(item.get("title") or f"Сцена {index}").strip()[:160]
        purpose = str(item.get("purpose") or item.get("description") or "").strip()[:1500]
        visual = str(item.get("visual_prompt") or item.get("visual") or purpose).strip()[:2200]
        camera = str(item.get("camera") or "Общий план, плавное движение камеры").strip()[:300]
        sound = str(item.get("sound") or "Атмосферный звук, музыка по настроению сцены").strip()[:300]
        try:
            duration = int(item.get("duration_seconds", 20))
        except (TypeError, ValueError):
            duration = 20
        scenes.append({"number": index, "title": scene_title, "purpose": purpose,
                       "visual_prompt": visual, "camera": camera, "sound": sound,
                       "duration_seconds": max(3, min(120, duration))})
    if len(scenes) != expected_scenes:
        raise ValueError(f"Модель вернула {len(scenes)} сцен вместо {expected_scenes}")
    if not logline:
        logline = "История будет развиваться через последовательные сцены и решения героев."
    return {"title": title, "logline": logline, "characters": characters, "scenes": scenes}


@app.post("/api/brain/plan")
async def brain_plan(payload: BrainPlanIn):
    instruction = (
        "Ты Virda Director — профессиональный русскоязычный сценарист и режиссёр. "
        "Пиши ВСЕ значения JSON только на естественном русском языке. Не используй английские названия сцен, "
        "английские термины камеры или английские описания. Имена собственные можно оставить как в исходной идее. "
        "Верни только один корректный JSON-объект, без Markdown и пояснений. "
        "Строгая схема: {title:string, logline:string, characters:[{name:string,description:string}], "
        "scenes:[{number:integer,title:string,purpose:string,visual_prompt:string,camera:string,sound:string,duration_seconds:integer}]}. "
        f"Нужно ровно {payload.scene_count} сцен. Каждая сцена должна логически продолжать предыдущую. "
        "Сохраняй одинаковые имена, внешность, одежду, характеры и отношения персонажей во всех сценах. "
        "В visual_prompt повторяй важные визуальные признаки присутствующих героев, не меняй их случайно. "
        "camera описывай по-русски (например: крупный план, общий план, плавное движение камеры). "
        "sound описывай по-русски. Длительности сцен указывай в секундах."
    )
    user_message = (f"Идея фильма: {payload.idea}\nЖанр: {payload.genre}\n"
                    f"Общая длительность: {payload.duration_minutes} минут\n"
                    f"Количество сцен: ровно {payload.scene_count}.\n"
                    "Сделай цельную историю с завязкой, развитием, кульминацией и завершением.")
    request = BrainChatIn(message=user_message, system=instruction, temperature=0.35,
                          max_tokens=min(2048, 500 + payload.scene_count * 220))
    result = await _local_completion(request, instruction)
    try:
        plan = _clean_plan(_extract_json_object(result["answer"]), payload.scene_count)
    except (ValueError, json.JSONDecodeError) as first_error:
        repair = BrainChatIn(
            message=("Исправь следующий сценарный ответ. Верни только валидный JSON по указанной схеме. "
                     "Все текстовые значения должны быть на русском. Сохрани идею и ровно "
                     f"{payload.scene_count} сцен.\nОшибка проверки: {first_error}\nОтвет модели:\n{result['answer'][:9000]}"),
            system=instruction, temperature=0.15, max_tokens=1800)
        repaired = await _local_completion(repair, instruction)
        try:
            plan = _clean_plan(_extract_json_object(repaired["answer"]), payload.scene_count)
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(502, f"Не удалось получить корректный сценарий от локальной модели: {exc}")
        result = repaired
    if _has_english_phrases(plan):
        localization = BrainChatIn(
            message=("Отредактируй сценарий: переведи все названия и описания на естественный русский язык. "
                     "Не переводи имена собственные персонажей. Не меняй сюжет, число сцен и структуру. "
                     "Верни только валидный JSON по схеме из системной инструкции.\n"
                     + json.dumps(plan, ensure_ascii=False)),
            system=instruction, temperature=0.1, max_tokens=1800)
        localized = await _local_completion(localization, instruction)
        try:
            plan = _clean_plan(_extract_json_object(localized["answer"]), payload.scene_count)
            result = localized
        except (ValueError, json.JSONDecodeError):
            # Keep the already validated plan rather than losing a usable result.
            pass
    return {"answer": json.dumps(plan, ensure_ascii=False, indent=2), "plan": plan,
            "model": result.get("model", "local GGUF"), "runtime": "local",
            "cloud_used": False, "validated": True}


@app.get("/api/device/profile")
def device_profile():
    """Return the confirmed target Android hardware and conservative runtime policy."""
    profile_path = BASE.parent / "configs" / "device_profiles" / "poco_m6_pro_4g.json"
    if not profile_path.exists():
        raise HTTPException(404, "Профиль устройства не найден")
    return json.loads(profile_path.read_text(encoding="utf-8"))

@app.get("/api/projects")
def projects():
    with db() as con: return [dict(r) for r in con.execute("SELECT * FROM projects ORDER BY created_at DESC")]
@app.post("/api/projects")
def create_project(payload: ProjectIn):
    pid=str(uuid.uuid4())
    with db() as con: con.execute("INSERT INTO projects VALUES(?,?,?,?)",(pid,payload.title,payload.description,time.time()))
    return {"id":pid,**payload.dict()}
@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str):
    with db() as con:
        if not con.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
            raise HTTPException(404, "Проект не найден")
        shot_ids = [row["id"] for row in con.execute("SELECT id FROM shots WHERE project_id=?", (project_id,))]
        if shot_ids:
            con.executemany("DELETE FROM jobs WHERE shot_id=?", [(shot_id,) for shot_id in shot_ids])
        con.execute("DELETE FROM projects WHERE id=?", (project_id,))
    return {"deleted": True}

@app.get("/api/projects/{project_id}/shots")
def list_shots(project_id:str):
    with db() as con:
        if not con.execute("SELECT 1 FROM projects WHERE id=?",(project_id,)).fetchone(): raise HTTPException(404,"Проект не найден")
        return [dict(r) for r in con.execute("SELECT * FROM shots WHERE project_id=? ORDER BY position,created_at,id",(project_id,))]
@app.post("/api/projects/{project_id}/shots")
def create_shot(project_id:str,payload:ShotIn):
    sid=str(uuid.uuid4())
    with db() as con:
        if not con.execute("SELECT 1 FROM projects WHERE id=?",(project_id,)).fetchone(): raise HTTPException(404,"Проект не найден")
        position = con.execute("SELECT COALESCE(MAX(position),-1)+1 FROM shots WHERE project_id=?", (project_id,)).fetchone()[0]
        con.execute("INSERT INTO shots(id,project_id,title,prompt,duration,aspect_ratio,subtitle,transition,position,workflow,prompt_node_id,prompt_input_key,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(sid,project_id,payload.title,payload.prompt,payload.duration,payload.aspect_ratio,payload.subtitle,payload.transition,position,payload.workflow,payload.prompt_node_id,payload.prompt_input_key,time.time()))
    return {"id":sid,"project_id":project_id,**payload.dict()}
@app.put("/api/projects/{project_id}/shots/order")
def reorder_shots(project_id: str, payload: ShotOrderIn):
    if len(payload.shot_ids) != len(set(payload.shot_ids)):
        raise HTTPException(400, "Список сцен содержит повторы")
    with db() as con:
        if not con.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
            raise HTTPException(404, "Проект не найден")
        existing = [row["id"] for row in con.execute(
            "SELECT id FROM shots WHERE project_id=? ORDER BY position,created_at,id", (project_id,)
        )]
        if set(existing) != set(payload.shot_ids) or len(existing) != len(payload.shot_ids):
            raise HTTPException(400, "Список должен содержать все сцены проекта ровно по одному разу")
        for index, shot_id in enumerate(payload.shot_ids):
            con.execute("UPDATE shots SET position=? WHERE id=? AND project_id=?", (index, shot_id, project_id))
    return {"saved": True, "shot_ids": payload.shot_ids}


@app.put("/api/shots/{shot_id}")
def update_shot(shot_id:str,payload:ShotIn):
    with db() as con:
        cur=con.execute("UPDATE shots SET title=?,prompt=?,duration=?,aspect_ratio=?,subtitle=?,transition=?,workflow=?,prompt_node_id=?,prompt_input_key=? WHERE id=?",(payload.title,payload.prompt,payload.duration,payload.aspect_ratio,payload.subtitle,payload.transition,payload.workflow,payload.prompt_node_id,payload.prompt_input_key,shot_id))
        if cur.rowcount==0: raise HTTPException(404,"Сцена не найдена")
    return {"id":shot_id,**payload.dict()}

@app.delete("/api/shots/{shot_id}")
def delete_shot(shot_id:str):
    with db() as con:
        cur=con.execute("DELETE FROM shots WHERE id=?",(shot_id,))
        if cur.rowcount==0: raise HTTPException(404,"Сцена не найдена")
    return {"deleted":True}

@app.post("/api/projects/{project_id}/production/start")
def start_production(project_id:str):
    """Queue every scene in order for autonomous sequential rendering."""
    rid=str(uuid.uuid4()); now=time.time()
    with db() as con:
        if not con.execute("SELECT 1 FROM projects WHERE id=?",(project_id,)).fetchone():
            raise HTTPException(404,"Проект не найден")
        shots=con.execute("SELECT id,workflow FROM shots WHERE project_id=? ORDER BY position,created_at,id",(project_id,)).fetchall()
        if not shots: raise HTTPException(400,"В проекте пока нет сцен")
        if any(not s["workflow"] for s in shots):
            raise HTTPException(400,"Добавь ComfyUI API workflow во все сцены перед автономным запуском")
        con.execute("INSERT INTO production_runs VALUES(?,?,?,?,?)",(rid,project_id,"queued",now,now))
        for shot in shots:
            con.execute("INSERT INTO production_tasks(id,run_id,shot_id,status,attempts,max_attempts,created_at,updated_at) VALUES(?,?,?,'queued',0,2,?,?)",
                        (str(uuid.uuid4()),rid,shot["id"],now,now))
    return production_status(rid)

@app.get("/api/projects/{project_id}/production/latest")
def latest_production(project_id:str):
    with db() as con:
        row=con.execute("SELECT id FROM production_runs WHERE project_id=? ORDER BY created_at DESC LIMIT 1",(project_id,)).fetchone()
    if not row: return None
    return production_status(row["id"])

@app.get("/api/production/{run_id}")
def production_status(run_id:str):
    with db() as con:
        run=con.execute("SELECT * FROM production_runs WHERE id=?",(run_id,)).fetchone()
        if not run: raise HTTPException(404,"Производственный запуск не найден")
        tasks=[dict(r) for r in con.execute("""SELECT t.id,t.shot_id,t.status,t.attempts,t.max_attempts,t.outputs,t.error,s.title
            FROM production_tasks t JOIN shots s ON s.id=t.shot_id WHERE t.run_id=? ORDER BY s.position,t.created_at,t.id""",(run_id,))]
    return {**dict(run),"tasks":tasks,"progress":round(100*sum(t["status"]=="completed" for t in tasks)/len(tasks)) if tasks else 0}

@app.get("/api/production/{run_id}/outputs/{task_id}/{output_index}")
async def production_output(run_id: str, task_id: str, output_index: int):
    with db() as con:
        task = con.execute("SELECT t.outputs FROM production_tasks t WHERE t.id=? AND t.run_id=?", (task_id, run_id)).fetchone()
    if not task:
        raise HTTPException(404, "Результат производства не найден")
    try:
        outputs = json.loads(task["outputs"] or "[]")
    except (TypeError, json.JSONDecodeError):
        raise HTTPException(502, "Некорректный список выходных файлов ComfyUI")
    if not isinstance(outputs, list) or output_index < 0 or output_index >= len(outputs):
        raise HTTPException(404, "Выходной файл не найден")
    item = outputs[output_index]
    if not isinstance(item, dict):
        raise HTTPException(502, "Некорректные метаданные выходного файла")
    filename = item.get("filename")
    subfolder = item.get("subfolder", "")
    file_type = item.get("type", "output")
    if (not isinstance(filename, str) or not filename or filename in {".", ".."}
            or "/" in filename or "\\" in filename or any(ord(char) < 32 or ord(char) == 127 for char in filename)):
        raise HTTPException(502, "ComfyUI вернул небезопасное имя файла")
    if (not isinstance(subfolder, str)
            or any(part in {".", ".."} for part in subfolder.replace("\\", "/").split("/"))
            or any(ord(char) < 32 or ord(char) == 127 for char in subfolder)
            or not isinstance(file_type, str)
            or file_type not in {"output", "temp", "input"}):
        raise HTTPException(502, "ComfyUI вернул недопустимый путь результата")
    base, key = load_settings()
    if not base:
        raise HTTPException(503, "ComfyUI не настроен")
    headers = {"X-API-Key": key} if key else {}
    max_bytes = PRODUCTION_OUTPUT_MAX_BYTES
    body = bytearray()
    media_type = "application/octet-stream"
    try:
        async with httpx.AsyncClient(timeout=90, follow_redirects=False) as client:
            async with client.stream(
                "GET", f"{base}/view",
                params={"filename": filename, "subfolder": subfolder, "type": file_type},
                headers=headers,
            ) as upstream:
                upstream.raise_for_status()
                extension = Path(filename).suffix.lower()
                media_types = {
                    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                    ".webp": "image/webp", ".gif": "image/gif",
                    ".mp4": "video/mp4", ".webm": "video/webm",
                    ".mov": "video/quicktime", ".mkv": "video/x-matroska",
                }
                media_type = media_types.get(extension, "application/octet-stream")
                content_length = upstream.headers.get("content-length")
                if content_length and content_length.isdigit() and int(content_length) > max_bytes:
                    raise HTTPException(413, "Файл результата превышает лимит 200 МБ")
                async for chunk in upstream.aiter_bytes():
                    if len(body) + len(chunk) > max_bytes:
                        raise HTTPException(413, "Файл результата превышает лимит 200 МБ")
                    body.extend(chunk)
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, f"ComfyUI не смог отдать файл: HTTP {exc.response.status_code}")
    except httpx.HTTPError:
        raise HTTPException(502, "Не удалось получить результат из ComfyUI")
    safe_name = filename.replace("\\", "_").replace('"', "_")
    return Response(content=bytes(body), media_type=media_type, headers={"Content-Disposition": f'inline; filename="{safe_name}"', "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

@app.get("/api/brain/config")
def get_brain_config():
    with db() as con:
        row = con.execute("SELECT value FROM settings WHERE key='local_llm_url'").fetchone()
    return {"url": row["value"] if row else "http://127.0.0.1:8080", "cloud_fallback": False}

class BrainConfigIn(BaseModel):
    url: str = Field(default="http://127.0.0.1:8080", min_length=8, max_length=200)

@app.put("/api/brain/config")
def put_brain_config(payload: BrainConfigIn):
    try:
        url = normalize_local_llm_url(payload.url)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    with db() as con:
        con.execute("INSERT INTO settings(key,value) VALUES('local_llm_url',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (url,))
    return {"url": url, "cloud_fallback": False}

@app.get("/api/settings")
def get_settings():
    with db() as con: vals={r["key"]:r["value"] for r in con.execute("SELECT * FROM settings")}
    return {"comfy_url":vals.get("comfy_url",""),"comfy_api_key":vals.get("comfy_api_key","")}
@app.put("/api/settings")
def put_settings(payload:SettingsIn):
    url=payload.comfy_url.strip().rstrip("/")
    if url and not url.startswith(("http://","https://")): raise HTTPException(400,"Адрес ComfyUI должен начинаться с http:// или https://")
    with db() as con:
        con.execute("INSERT OR REPLACE INTO settings VALUES('comfy_url',?)",(url,))
        con.execute("INSERT OR REPLACE INTO settings VALUES('comfy_api_key',?)",(payload.comfy_api_key,))
    return {"saved":True}
def load_settings():
    with db() as con: vals={r["key"]:r["value"] for r in con.execute("SELECT * FROM settings")}
    return vals.get("comfy_url","").rstrip("/"),vals.get("comfy_api_key","")

@app.post("/api/shots/{shot_id}/generate")
async def generate(shot_id:str,payload:GenerateIn):
    with db() as con:
        if not con.execute("SELECT 1 FROM shots WHERE id=?",(shot_id,)).fetchone(): raise HTTPException(404,"Сцена не найдена")
    base,key=load_settings()
    if not base: raise HTTPException(400,"Сначала укажи адрес работающего ComfyUI в настройках.")
    try: workflow=json.loads(payload.workflow)
    except json.JSONDecodeError as exc: raise HTTPException(400,f"Некорректный JSON workflow: {exc.msg}")
    node=workflow.get(str(payload.prompt_node_id))
    if not isinstance(node,dict): raise HTTPException(400,f"Не найден узел {payload.prompt_node_id}. Проверь ID узла.")
    inputs=node.get("inputs",{})
    if payload.prompt_input_key not in inputs: raise HTTPException(400,f"В узле нет поля {payload.prompt_input_key}. Проверь имя поля.")
    inputs[payload.prompt_input_key]=payload.prompt
    headers={"X-API-Key":key} if key else {}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response=await client.post(f"{base}/prompt",json={"prompt":workflow},headers=headers); response.raise_for_status(); data=response.json()
    except httpx.HTTPError as exc: raise HTTPException(502,f"Не удалось отправить задачу в ComfyUI: {exc}")
    prompt_id=data.get("prompt_id")
    if not prompt_id: raise HTTPException(502,f"ComfyUI не вернул prompt_id: {data}")
    jid=str(uuid.uuid4()); now=time.time()
    with db() as con: con.execute("INSERT INTO jobs(id,shot_id,prompt_id,status,message,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",(jid,shot_id,prompt_id,"queued","Задача отправлена в ComfyUI",now,now))
    return {"job_id":jid,"prompt_id":prompt_id,"status":"queued"}

@app.get("/api/jobs/{job_id}")
async def job_status(job_id:str):
    with db() as con: job=con.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
    if not job: raise HTTPException(404,"Задача не найдена")
    base,key=load_settings()
    if not base or not job["prompt_id"]: return dict(job)
    headers={"X-API-Key":key} if key else {}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response=await client.get(f"{base}/history/{job['prompt_id']}",headers=headers); response.raise_for_status(); history=response.json().get(job["prompt_id"],{})
        terminal_error = _comfy_terminal_error(history)
        if terminal_error:
            status = "failed"
            with db() as con:
                con.execute("UPDATE jobs SET status=?,message=?,updated_at=? WHERE id=?",
                            (status, terminal_error, time.time(), job_id))
            return {"id":job_id,"prompt_id":job["prompt_id"],"status":status,
                    "outputs":[], "message":terminal_error}
        outputs=[]
        for node_output in history.get("outputs",{}).values():
            for kind in ("videos","gifs","images"): outputs.extend(node_output.get(kind,[]))
        status="completed" if outputs else "running"
        with db() as con: con.execute("UPDATE jobs SET status=?,outputs=?,updated_at=? WHERE id=?",(status,json.dumps(outputs),time.time(),job_id))
        return {"id":job_id,"prompt_id":job["prompt_id"],"status":status,"outputs":outputs}
    except httpx.HTTPError as exc: return {"id":job_id,"prompt_id":job["prompt_id"],"status":job["status"],"message":f"Не удалось проверить ComfyUI: {exc}"}
