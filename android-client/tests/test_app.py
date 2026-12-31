from pathlib import Path
import asyncio
import time
import pytest
from fastapi.testclient import TestClient
import app.main as main

@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "virda-test.db")

def test_health():
    with TestClient(main.app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"
        assert r.json()["autonomous_director"] == "local planning queue"
        assert r.json()["mode"] == "android_offline_first"

def test_index():
    with TestClient(main.app) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert "Virda Video AI Studio" in r.text
        assert "startProduction" in r.text

def test_production_output_route_rejects_missing_and_unsafe_outputs():
    with TestClient(main.app) as client:
        project_id = client.get("/api/projects").json()[0]["id"]
        shot = client.get(f"/api/projects/{project_id}/shots").json()[0]
        payload = {
            "title": shot["title"], "prompt": shot["prompt"],
            "duration": shot["duration"], "aspect_ratio": shot["aspect_ratio"],
            "workflow": '{"6":{"inputs":{"text":"placeholder"}}}',
            "prompt_node_id": "6", "prompt_input_key": "text"
        }
        assert client.put(f"/api/shots/{shot['id']}", json=payload).status_code == 200
        run = client.post(f"/api/projects/{project_id}/production/start").json()
        task_id = run["tasks"][0]["id"]
        assert client.get(f"/api/production/{run['id']}/outputs/{task_id}/0").status_code == 404
        with main.db() as con:
            con.execute("UPDATE production_tasks SET outputs=? WHERE id=?",
                        ('[{"filename":"../escape.png","subfolder":"","type":"output"}]', task_id))
        response = client.get(f"/api/production/{run['id']}/outputs/{task_id}/0")
        assert response.status_code == 502
        assert "небезопасное" in response.json()["detail"]


def test_production_output_route_requires_configured_comfyui():
    with TestClient(main.app) as client:
        project_id = client.get("/api/projects").json()[0]["id"]
        shot = client.get(f"/api/projects/{project_id}/shots").json()[0]
        payload = {
            "title": shot["title"], "prompt": shot["prompt"],
            "duration": shot["duration"], "aspect_ratio": shot["aspect_ratio"],
            "workflow": '{"6":{"inputs":{"text":"placeholder"}}}',
            "prompt_node_id": "6", "prompt_input_key": "text"
        }
        assert client.put(f"/api/shots/{shot['id']}", json=payload).status_code == 200
        run = client.post(f"/api/projects/{project_id}/production/start").json()
        task_id = run["tasks"][0]["id"]
        with main.db() as con:
            con.execute("UPDATE production_tasks SET outputs=? WHERE id=?",
                        ('[{"filename":"scene.mp4","subfolder":"","type":"output"}]', task_id))
        response = client.get(f"/api/production/{run['id']}/outputs/{task_id}/0")
        assert response.status_code == 503
        assert "ComfyUI не настроен" in response.json()["detail"]
def test_projects():
    with TestClient(main.app) as client:
        r = client.get("/api/projects")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

def test_delete_project_cascades_scenes_runs_and_jobs():
    with TestClient(main.app) as client:
        project = client.post("/api/projects", json={"title": "Удаляемый проект", "description": ""}).json()
        project_id = project["id"]
        shot = client.post(f"/api/projects/{project_id}/shots", json={"title": "Сцена", "prompt": "Тестовая сцена"}).json()
        with main.db() as con:
            con.execute("UPDATE shots SET workflow=? WHERE id=?", ('{"6":{"inputs":{"text":"test"}}}', shot["id"]))
            con.execute("INSERT INTO jobs(id,shot_id,prompt_id,status,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                         ("job-test", shot["id"], "prompt-test", "queued", time.time(), time.time()))
        run = client.post(f"/api/projects/{project_id}/production/start")
        assert run.status_code == 200
        run_id = run.json()["id"]
        response = client.delete(f"/api/projects/{project_id}")
        assert response.status_code == 200
        assert response.json() == {"deleted": True}
        assert client.get(f"/api/projects/{project_id}/shots").status_code == 404
        assert client.get(f"/api/production/{run_id}").status_code == 404
        with main.db() as con:
            assert con.execute("SELECT 1 FROM jobs WHERE id='job-test'").fetchone() is None
            assert con.execute("SELECT 1 FROM production_tasks WHERE run_id=?", (run_id,)).fetchone() is None
        assert client.delete(f"/api/projects/{project_id}").status_code == 404

def test_autonomous_production_requires_workflows():
    with TestClient(main.app) as client:
        project_id = client.get("/api/projects").json()[0]["id"]
        r = client.post(f"/api/projects/{project_id}/production/start")
        assert r.status_code == 400
        assert "workflow" in r.json()["detail"].lower()

def test_production_uses_saved_scene_order():
    with TestClient(main.app) as client:
        project = client.post("/api/projects", json={"title": "Порядок сцен", "description": ""}).json()
        project_id = project["id"]
        scenes = []
        for title in ("Первая", "Вторая", "Третья"):
            scene = client.post(f"/api/projects/{project_id}/shots", json={
                "title": title, "prompt": f"Описание сцены {title}"
            }).json()
            updated = client.put(f"/api/shots/{scene['id']}", json={
                "title": scene["title"], "prompt": scene["prompt"],
                "duration": scene["duration"], "aspect_ratio": scene["aspect_ratio"],
                "subtitle": scene["subtitle"], "transition": scene["transition"],
                "workflow": '{"6":{"inputs":{"text":"placeholder"}}}',
                "prompt_node_id": "6", "prompt_input_key": "text"
            })
            assert updated.status_code == 200
            scenes.append(scene["id"])
        desired = [scenes[2], scenes[0], scenes[1]]
        reordered = client.put(
            f"/api/projects/{project_id}/shots/order", json={"shot_ids": desired}
        )
        assert reordered.status_code == 200
        run = client.post(f"/api/projects/{project_id}/production/start")
        assert run.status_code == 200
        assert [task["shot_id"] for task in run.json()["tasks"]] == desired


def test_autonomous_production_creates_persistent_run():
    with TestClient(main.app) as client:
        project_id = client.get("/api/projects").json()[0]["id"]
        shot = client.get(f"/api/projects/{project_id}/shots").json()[0]
        payload = {
            "title": shot["title"], "prompt": shot["prompt"],
            "duration": shot["duration"], "aspect_ratio": shot["aspect_ratio"],
            "workflow": '{"6":{"inputs":{"text":"placeholder"}}}',
            "prompt_node_id": "6", "prompt_input_key": "text"
        }
        assert client.put(f"/api/shots/{shot['id']}", json=payload).status_code == 200
        run = client.post(f"/api/projects/{project_id}/production/start")
        assert run.status_code == 200
        data = run.json()
        assert data["status"] == "queued"
        assert len(data["tasks"]) >= 1
        assert client.get(f"/api/production/{data['id']}").status_code == 200


def test_confirmed_device_profile():
    with TestClient(main.app) as client:
        r = client.get("/api/device/profile")
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "confirmed_from_user_screenshot"
        assert data["ram_gb_physical"] == 12
        assert data["ram_extension_gb_storage_based"] == 4
        assert data["device_model_code"] == "2312FPCA6G"

def test_brain_config_rejects_non_local_endpoint():
    with TestClient(main.app) as client:
        r = client.put("/api/brain/config", json={"url": "https://example.com"})
        assert r.status_code == 400
        assert "локальный" in r.json()["detail"].lower()

def test_brain_config_accepts_loopback_only():
    with TestClient(main.app) as client:
        r = client.put("/api/brain/config", json={"url": "http://127.0.0.1:8080"})
        assert r.status_code == 200
        assert r.json()["cloud_fallback"] is False

def test_brain_status_reports_missing_local_runtime():
    with TestClient(main.app) as client:
        r = client.get("/api/brain/status")
        assert r.status_code == 200
        assert r.json()["available"] is False
        assert r.json()["cloud_fallback"] is False

def test_director_tab_is_present():
    with TestClient(main.app) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert 'id="director"' in r.text
        assert 'createFilmPlan' in r.text



def test_scene_subtitles_are_persisted_and_exported():
    root = Path(__file__).resolve().parents[1]
    html = (root / "app" / "static" / "index.html").read_text()
    exporter = (root / "app" / "static" / "media-export.js").read_text()
    assert 'id="shotSubtitle"' in html
    assert "subtitle TEXT NOT NULL DEFAULT" in (root / "app" / "main.py").read_text()
    assert "scene.subtitle" in exporter
    with TestClient(main.app) as client:
        project_id = client.get("/api/projects").json()[0]["id"]
        response = client.post(f"/api/projects/{project_id}/shots", json={
            "title": "Диалог", "prompt": "Два героя встречаются", "subtitle": "Я тебя ждал."
        })
        assert response.status_code == 200
        shot_id = response.json()["id"]
        saved = client.get(f"/api/projects/{project_id}/shots").json()
        assert next(s for s in saved if s["id"] == shot_id)["subtitle"] == "Я тебя ждал."


def test_multitrack_timeline_is_present_and_tracks_project_scenes():
    root = Path(__file__).resolve().parents[1]
    html = (root / "app" / "static" / "index.html").read_text()
    app_js = (root / "app" / "static" / "app.js").read_text()
    css = (root / "app" / "static" / "style.css").read_text()
    assert 'id="videoTrack"' in html
    assert 'id="subtitleTrack"' in html
    assert 'id="audioTrack"' in html
    assert "function renderTimeline(shots)" in app_js
    assert 'renderTimeline(shots)' in app_js
    assert ".timeline-audio-clip" in css


def test_offline_animatic_export_is_present():
    root = Path(__file__).resolve().parents[1]
    html = (root / "app" / "static" / "index.html").read_text()
    exporter = (root / "app" / "static" / "media-export.js").read_text()
    assert 'id="exportFilm"' in html
    assert 'id="filmSoundtrack"' in html
    assert "MediaRecorder" in exporter
    assert "captureStream" in exporter
    assert "createMediaStreamDestination" in exporter
    assert "for (const {source,startOffset} of audioSources)" in exporter
    assert "source.start(audioContext.currentTime+startOffset)" in exporter


def test_service_worker_does_not_cache_api_responses():
    root = Path(__file__).resolve().parents[1]
    worker = (root / "app" / "static" / "sw.js").read_text()
    assert 'url.pathname.startsWith("/api/")' in worker



def test_brain_config_rejects_spoofed_localhost_urls():
    invalid_urls = [
        "https://127.0.0.1:8080",
        "http://127.0.0.1.evil.example:8080",
        "http://localhost.evil.example:8080",
        "http://127.0.0.1:8080@attacker.example",
        "http://localhost:8080/path",
        "http://localhost:99999",
    ]
    with TestClient(main.app) as client:
        for url in invalid_urls:
            response = client.put("/api/brain/config", json={"url": url})
            assert response.status_code == 400, url


def test_comfy_error_detection():
    assert main._comfy_terminal_error({
        "status": {"status_str": "error", "messages": [["execution_error", {"message": "bad node"}]]},
        "outputs": {}
    })
    assert main._comfy_terminal_error({"status": {"completed": True}, "outputs": {}})
    assert main._comfy_terminal_error({"status": {"status_str": "running"}, "outputs": {}}) is None


def test_director_marks_overdue_render_failed(monkeypatch):
    monkeypatch.setattr(main, "DIRECTOR_TASK_TIMEOUT_SECONDS", 60)
    with TestClient(main.app) as client:
        project_id = client.get("/api/projects").json()[0]["id"]
        shot = client.get(f"/api/projects/{project_id}/shots").json()[0]
        payload = {
            "title": shot["title"], "prompt": shot["prompt"],
            "duration": shot["duration"], "aspect_ratio": shot["aspect_ratio"],
            "workflow": '{"6":{"inputs":{"text":"placeholder"}}}',
            "prompt_node_id": "6", "prompt_input_key": "text"
        }
        assert client.put(f"/api/shots/{shot['id']}", json=payload).status_code == 200
        run = client.post(f"/api/projects/{project_id}/production/start").json()
        with main.db() as con:
            con.execute(
                "UPDATE production_tasks SET status='running',prompt_id='test-prompt',started_at=? WHERE run_id=?",
                (time.time() - 120, run["id"])
            )
        asyncio.run(main.director_tick())
        result = client.get(f"/api/production/{run['id']}").json()
        assert result["tasks"][0]["status"] == "failed"
        assert "времени" in result["tasks"][0]["error"].lower()


def test_database_enables_foreign_keys_and_closes_connections():
    with main.db() as con:
        assert con.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    with pytest.raises(Exception):
        con.execute("SELECT 1")


def test_scene_order_can_be_rearranged_and_is_persisted():
    with TestClient(main.app) as client:
        project_id = client.get("/api/projects").json()[0]["id"]
        first = client.post(f"/api/projects/{project_id}/shots", json={
            "title": "Первая", "prompt": "Описание первой сцены"
        }).json()
        second = client.post(f"/api/projects/{project_id}/shots", json={
            "title": "Вторая", "prompt": "Описание второй сцены"
        }).json()
        before = client.get(f"/api/projects/{project_id}/shots").json()
        assert [s["id"] for s in before[-2:]] == [first["id"], second["id"]]
        ordered = [second["id"], first["id"]] + [s["id"] for s in before[:-2]]
        response = client.put(f"/api/projects/{project_id}/shots/order", json={"shot_ids": ordered})
        assert response.status_code == 200
        after = client.get(f"/api/projects/{project_id}/shots").json()
        assert [s["id"] for s in after[:2]] == [second["id"], first["id"]]


def test_scene_order_rejects_missing_or_duplicate_ids():
    with TestClient(main.app) as client:
        project_id = client.get("/api/projects").json()[0]["id"]
        shots = client.get(f"/api/projects/{project_id}/shots").json()
        response = client.put(f"/api/projects/{project_id}/shots/order",
                              json={"shot_ids": [shots[0]["id"], shots[0]["id"]]})
        assert response.status_code == 400


def test_scene_transition_is_saved_and_validated():
    with TestClient(main.app) as client:
        project_id = client.get("/api/projects").json()[0]["id"]
        scene = client.post(f"/api/projects/{project_id}/shots", json={
            "title": "Переход", "prompt": "Проверка плавного перехода", "transition": "fade"
        })
        assert scene.status_code == 200
        assert scene.json()["transition"] == "fade"
        updated = client.put(f"/api/shots/{scene.json()['id']}", json={
            "title": "Переход", "prompt": "Проверка плавного перехода", "transition": "cut"
        })
        assert updated.status_code == 200
        assert updated.json()["transition"] == "cut"
        invalid = client.put(f"/api/shots/{scene.json()['id']}", json={
            "title": "Переход", "prompt": "Проверка плавного перехода", "transition": "wipe"
        })
        assert invalid.status_code == 422


def test_soundtrack_volume_and_start_offset_controls_are_wired_to_export():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    html = (root / "app/static/index.html").read_text(encoding="utf-8")
    app_js = (root / "app/static/app.js").read_text(encoding="utf-8")
    export_js = (root / "app/static/media-export.js").read_text(encoding="utf-8")
    assert 'id="musicVolume"' in html
    assert 'id="musicStart"' in html
    assert 'audioSettings' in app_js
    assert 'audioSettings[item.key]' in export_js
    assert 'settings.startOffset' in export_js
    assert 'gain.gain.value' in export_js


def test_independent_voiceover_and_music_tracks_are_mixed_separately():
    root = Path(__file__).resolve().parents[1]
    html = (root / "app/static/index.html").read_text(encoding="utf-8")
    app_js = (root / "app/static/app.js").read_text(encoding="utf-8")
    exporter = (root / "app/static/media-export.js").read_text(encoding="utf-8")
    assert 'id="filmVoiceTrack"' in html
    assert 'id="voiceVolume"' in html
    assert 'id="voiceStart"' in html
    assert 'id="voiceTrack"' in html
    assert 'voice:$("filmVoiceTrack")' not in app_js
    assert 'voice:voiceTrack' in app_js
    assert 'audioSettings[item.key]' in exporter
    assert 'source.loop = item.key === "music"' in exporter
    assert 'audioSources.forEach' in exporter


def test_microphone_voiceover_recording_is_wired_to_voice_track():
    root = Path(__file__).resolve().parents[1]
    html = (root / "app/static/index.html").read_text(encoding="utf-8")
    app_js = (root / "app/static/app.js").read_text(encoding="utf-8")
    assert 'id="recordVoice"' in html
    assert 'id="stopVoice"' in html
    assert 'id="voiceRecordStatus"' in html
    assert 'navigator.mediaDevices.getUserMedia' in app_js
    assert 'new MediaRecorder' in app_js
    assert 'filmVoiceTrack").files=transfer.files' in app_js


def test_empty_microphone_recording_does_not_replace_voice_track():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert "if(!blob.size)" in app_js
    assert "Пустая запись не добавлена" in app_js
    assert "voiceRecorder=null;voiceChunks=[]" in app_js


def test_offline_export_can_be_cancelled_and_cleans_up():
    root = Path(__file__).resolve().parents[1]
    html = (root / "app" / "static" / "index.html").read_text(encoding="utf-8")
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    exporter = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    assert 'id="cancelExport"' in html
    assert "new AbortController()" in app_js
    assert "exportController?.abort()" in app_js
    assert "exportController.signal" in app_js
    assert "signal?.aborted" in exporter
    assert "stream.getTracks().forEach(track => track.stop())" in exporter


def test_video_export_supports_landscape_portrait_and_square_formats():
    root = Path(__file__).resolve().parents[1]
    html = (root / "app" / "static" / "index.html").read_text(encoding="utf-8")
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    exporter = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    assert 'id="exportRatio"' in html
    assert 'value="9:16"' in html and 'value="1:1"' in html
    assert 'exportRatio' in app_js
    assert "aspectRatio === '9:16' ? [720,1280]" in exporter
    assert "aspectRatio === '1:1' ? [900,900]" in exporter
    assert "drawFrame(ctx, shot, bitmap, i, shots.length, elapsed / sceneMs, width, height)" in exporter


def test_export_frame_preparation_is_sequential_and_cancellable():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert "for (let index = 0; index < shots.length; index++)" in app_js
    assert "if (exportController.signal.aborted) throw new Error(\"Экспорт отменён.\")" in app_js
    assert "Подготовка кадров:" in app_js
    assert "await VirdaOffline.getShotImage(shot.id)" in app_js


def test_export_releases_decoded_scene_images_after_each_scene():
    root = Path(__file__).resolve().parents[1]
    exporter = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    assert "if (bitmap?.close) bitmap.close();" in exporter
    assert "if (previousBitmap?.close) previousBitmap.close();" in exporter
    assert "Release decoded image memory" in exporter


def test_export_duration_is_validated_before_loading_scene_images():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    validation = app_js.index("const totalSeconds = shots.reduce")
    image_load = app_js.index("await VirdaOffline.getShotImage(shot.id)")
    assert validation < image_load
    assert "if (totalSeconds > 180)" in app_js


def test_export_reports_unreadable_scene_images():
    root = Path(__file__).resolve().parents[1]
    exporter = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    assert "Не удалось открыть изображение сцены" in exporter
    assert "catch (error) { throw new Error" in exporter


def test_export_cancellation_is_checked_during_audio_preparation():
    root = Path(__file__).resolve().parents[1]
    exporter = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    audio_loop = exporter.index("for (const item of activeAudioFiles)")
    audio_decode = exporter.index("await audioContext.decodeAudioData", audio_loop)
    assert exporter.index("if (signal?.aborted)", audio_loop) < audio_decode
    assert "if (signal?.aborted) throw new Error('Экспорт отменён.');" in exporter[audio_decode:]


def test_export_limits_scene_and_total_image_payload_sizes():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert "const maxSceneImageBytes = 30 * 1024 * 1024" in app_js
    assert "const maxProjectImageBytes = 100 * 1024 * 1024" in app_js
    assert "imageBlob.size > maxSceneImageBytes" in app_js
    assert "totalImageBytes > maxProjectImageBytes" in app_js


def test_export_requires_at_least_one_scene_image():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert "let preparedImageCount = 0" in app_js
    assert "if (imageBlob) preparedImageCount++;" in app_js
    assert "if (!preparedImageCount) throw new Error" in app_js
    assert "Добавь хотя бы один ключевой кадр перед экспортом." in app_js


def test_audio_export_limits_payload_before_decoding():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    assert "const maxAudioTrackBytes = 50 * 1024 * 1024;" in renderer
    assert "const maxTotalAudioBytes = 80 * 1024 * 1024;" in renderer
    assert "if (totalAudioBytes > maxTotalAudioBytes)" in renderer
    assert renderer.index("if (totalAudioBytes > maxTotalAudioBytes)") < renderer.index("decodeAudioData")
    assert renderer.index("if (totalAudioBytes > maxTotalAudioBytes)") < renderer.index("canvas.captureStream(FPS)")


def test_export_checks_abort_before_allocating_browser_resources():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    render_start = renderer.index("async function render(")
    early_abort = renderer.index("if (signal?.aborted) throw new Error('Экспорт отменён.');", render_start)
    capability_check = renderer.index("HTMLCanvasElement.prototype.captureStream", render_start)
    assert early_abort < capability_check


def test_export_checks_abort_after_image_decoding():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    scene_decode = renderer.index("bitmap = await createImageBitmap(shot.image_blob)")
    scene_abort = renderer.index("if (signal?.aborted) throw new Error('Экспорт отменён.');", scene_decode)
    transition_decode = renderer.index("previousBitmap = await createImageBitmap(shots[i - 1].image_blob)")
    transition_abort = renderer.index("if (signal?.aborted) throw new Error('Экспорт отменён.');", transition_decode)
    assert scene_abort > scene_decode
    assert transition_abort > transition_decode


def test_export_reports_transition_image_decode_errors():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    transition_block = renderer[renderer.index("if (transitionMs > 0"):renderer.index("if (signal?.aborted)", renderer.index("if (transitionMs > 0"))]
    assert "Не удалось подготовить изображение для перехода" in transition_block
    assert "catch (_) {}" not in transition_block


def test_export_checks_abort_before_recorder_start():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    recorder_start = renderer.index("recorder.start(1000)")
    abort_guard = renderer.rindex("if (signal?.aborted) throw new Error('Экспорт отменён.');", 0, recorder_start)
    assert abort_guard < recorder_start


def test_export_checks_abort_after_audio_context_resume():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    resume = renderer.index("await audioContext.resume();")
    abort_guard = renderer.index("if (signal?.aborted) throw new Error('Экспорт отменён.');", resume)
    recorder_create = renderer.index("new MediaRecorder(stream", resume)
    assert resume < abort_guard < recorder_create


def test_export_rejects_oversized_decoded_images_and_closes_them():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    assert "const MAX_IMAGE_PIXELS = 16 * 1024 * 1024" in renderer
    assert "bitmap.width * bitmap.height > MAX_IMAGE_PIXELS" in renderer
    assert "previousBitmap.width * previousBitmap.height > MAX_IMAGE_PIXELS" in renderer
    assert "bitmap.close(); bitmap = null;" in renderer
    assert "previousBitmap.close(); previousBitmap = null;" in renderer


def test_export_rejects_output_file_over_250_megabytes():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    assert "const MAX_OUTPUT_BYTES = 250 * 1024 * 1024" in renderer
    assert "let recordedBytes = 0" in renderer
    assert "recordedBytes += event.data.size" in renderer
    assert "if (recordedBytes > MAX_OUTPUT_BYTES)" in renderer
    assert "Готовый файл превысил 250 МБ" in renderer
    assert "if (recorder.state !== 'inactive') recorder.stop();" in renderer


def test_export_stops_recording_when_output_exceeds_size_limit():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    assert "const MAX_OUTPUT_BYTES = 250 * 1024 * 1024" in renderer
    assert "let recordedBytes = 0" in renderer
    assert "recordedBytes += event.data.size" in renderer
    assert "if (recordedBytes > MAX_OUTPUT_BYTES)" in renderer
    assert "Экспорт остановлен, чтобы освободить память" in renderer
    assert "if (recorder.state !== 'inactive') recorder.stop();" in renderer


def test_export_handles_recorder_errors_without_early_rejected_stop_promise():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    error_handler = renderer[renderer.index("recorder.onerror = event => {"):renderer.index("recorder.onstop = () => stopResolve();")]
    assert "failure = event.error || new Error('Ошибка видеокодера')" in error_handler
    assert "stopReject" not in error_handler
    assert "recorder.onstop = () => stopResolve();" in renderer
    assert "if (failure) throw failure;" in renderer


def test_export_stop_promise_only_resolves_after_recorder_stops():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    assert "let failure = null, stopResolve;" in renderer
    assert "new Promise(resolve => { stopResolve = resolve; })" in renderer
    assert "stopReject" not in renderer
    assert "recorder.onstop = () => stopResolve();" in renderer


def test_export_releases_recorded_chunk_references_in_finally():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    cleanup = renderer[renderer.index("    } finally {", renderer.index("async function render")):]
    assert "chunks.length = 0;" in cleanup
    assert cleanup.index("chunks.length = 0;") < cleanup.index("bitmaps.forEach")
    assert "stream.getTracks().forEach(track => track.stop())" in cleanup


def test_export_ignores_recorder_chunks_after_failure():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    handler = renderer[renderer.index("recorder.ondataavailable = event => {"):renderer.index("recorder.onerror = event => {")]
    assert "if (failure || !event.data || !event.data.size) return;" in handler
    assert handler.index("if (failure ||") < handler.index("recordedBytes += event.data.size")


def test_export_builds_final_blob_before_releasing_chunk_array():
    root = Path(__file__).resolve().parents[1]
    renderer = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    blob_create = renderer.index("outputBlob = new Blob(chunks, {type: mimeType});")
    blob_return = renderer.index("return outputBlob;", blob_create)
    chunk_release = renderer.index("chunks.length = 0;", blob_return)
    assert blob_create < blob_return < chunk_release


def test_export_checks_audio_payload_limits_before_loading_scene_images():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    audio_check = app_js.index("const maxAudioTrackBytes = 50 * 1024 * 1024")
    image_load = app_js.index("await VirdaOffline.getShotImage(shot.id)")
    assert audio_check < image_load
    assert "const maxTotalAudioBytes = 80 * 1024 * 1024" in app_js
    assert "file.size > maxAudioTrackBytes" in app_js


def test_export_limits_decoded_audio_memory_before_creating_audio_sources():
    root = Path(__file__).resolve().parents[1]
    exporter = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    decoded_limit = exporter.index("const maxDecodedAudioBytes = 160 * 1024 * 1024")
    decoded_size = exporter.index("decodedAudioBytes += audioBuffer.length * audioBuffer.numberOfChannels * 4")
    reject = exporter.index("if (decodedAudioBytes > maxDecodedAudioBytes)")
    create_source = exporter.index("const source = audioContext.createBufferSource()", decoded_size)
    assert decoded_limit < decoded_size < reject < create_source


def test_export_checks_cancellation_after_reading_audio_file_before_decode():
    root = Path(__file__).resolve().parents[1]
    exporter = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    read_audio = exporter.index("const audioData = await item.file.arrayBuffer();")
    abort_check = exporter.index("if (signal?.aborted) throw new Error('Экспорт отменён.');", read_audio)
    decode_audio = exporter.index("await audioContext.decodeAudioData(audioData)", read_audio)
    assert read_audio < abort_check < decode_audio


def test_export_does_not_wait_for_stop_event_when_recorder_start_fails():
    root = Path(__file__).resolve().parents[1]
    exporter = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    started_flag = exporter.index("let recorderStarted = false;")
    start_call = exporter.index("recorder.start(1000);")
    set_started = exporter.index("recorderStarted = true;", start_call)
    catch_block = exporter.index("} catch (error) {", set_started)
    guarded_wait = exporter.index("if (recorderStarted) { try { await stopped; }", catch_block)
    assert started_flag < start_call < set_started < guarded_wait


def test_export_checks_cancellation_after_recorder_starts_before_audio_playback():
    root = Path(__file__).resolve().parents[1]
    exporter = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    start = exporter.index("recorder.start(1000);")
    started = exporter.index("recorderStarted = true;", start)
    abort_check = exporter.index("if (signal?.aborted) throw new Error('Экспорт отменён.');", started)
    audio_start = exporter.index("source.start(audioContext.currentTime+startOffset)", abort_check)
    assert start < started < abort_check < audio_start


def test_export_checks_cancellation_before_starting_each_audio_track():
    root = Path(__file__).resolve().parents[1]
    exporter = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    audio_loop = exporter.index("for (const {source,startOffset} of audioSources)")
    abort_check = exporter.index("if (signal?.aborted) throw new Error('Экспорт отменён.');", audio_loop)
    source_start = exporter.index("source.start(audioContext.currentTime+startOffset)", audio_loop)
    assert audio_loop < abort_check < source_start


def test_audio_timeline_controls_update_without_reloading_project_scenes():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert "let cachedTimelineShots=[];" in app_js
    assert "cachedTimelineShots=shots;" in app_js
    listener = app_js[app_js.index('["musicVolume","musicStart","voiceVolume","voiceStart"]'):app_js.index("let exportController")]
    assert "renderTimeline(cachedTimelineShots)" in listener
    assert "await api(" not in listener


def test_export_rejects_audio_tracks_starting_at_or_after_film_end():
    root = Path(__file__).resolve().parents[1]
    exporter = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    validation = exporter.index("for (const item of activeAudioFiles)")
    check = exporter.index("if (startOffset >= totalSeconds)", validation)
    allocation = exporter.index("const canvas = document.createElement('canvas')", check)
    assert validation < check < allocation
    assert "должно быть раньше окончания фильма" in exporter


def test_export_frame_wait_is_interruptible_by_abort_signal():
    root = Path(__file__).resolve().parents[1]
    exporter = (root / "app" / "static" / "media-export.js").read_text(encoding="utf-8")
    helper = exporter[exporter.index("function waitForFrame(signal)"):exporter.index("function drawFrame", exporter.index("function waitForFrame(signal)"))]
    assert "signal?.addEventListener('abort', onAbort, {once:true})" in helper
    assert "cancelAnimationFrame(frameId)" in helper
    assert "reject(new Error('Экспорт отменён.'))" in helper
    assert "await waitForFrame(signal);" in exporter


def test_export_checks_cancellation_immediately_after_loading_each_scene_image():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    read_image = app_js.index("const imageBlob = await VirdaOffline.getShotImage(shot.id);")
    abort_check = app_js.index('if (exportController.signal.aborted) throw new Error("Экспорт отменён.");', read_image)
    image_size_check = app_js.index("if (imageBlob) {", abort_check)
    assert read_image < abort_check < image_size_check


def test_export_checks_cancellation_after_loading_project_shots():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    load_shots = app_js.index("const shots = await api(")
    abort_check = app_js.index('if (exportController.signal.aborted) throw new Error("Экспорт отменён.");', load_shots)
    validate_shots = app_js.index("if (!shots.length)", load_shots)
    assert load_shots < abort_check < validate_shots


def test_export_passes_abort_signal_to_project_scene_request():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    request = app_js.index("const shots = await api(")
    request_end = app_js.index(";", request)
    assert "{signal:exportController.signal}" in app_js[request:request_end]
    api_start = app_js.index("async function api(")
    api_end = app_js.index("\nfunction toast", api_start)
    api_helper = app_js[api_start:api_end]
    assert 'if(opts.signal?.aborted) throw new Error("Экспорт отменён.");' in api_helper


def test_offline_export_request_checks_abort_after_local_scene_read():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    api_start = app_js.index("async function api(")
    api_end = app_js.index("\nfunction toast", api_start)
    api_helper = app_js[api_start:api_end]
    assert "const result=await VirdaOffline.route(url,opts)" in api_helper
    assert 'if(opts.signal?.aborted) throw new Error("Экспорт отменён."); return result;' in api_helper


def test_service_worker_cache_version_refreshes_offline_app_shell():
    root = Path(__file__).resolve().parents[1]
    static = root / "app" / "static"
    sw = (static / "sw.js").read_text(encoding="utf-8")
    assert 'const CACHE = "virda-video-offline-v9";' in sw
    for asset in ["/static/app.js", "/static/offline-store.js", "/static/media-export.js"]:
        assert asset in sw


def test_offline_indexeddb_operations_reject_when_transactions_abort():
    root = Path(__file__).resolve().parents[1]
    store = (root / "app" / "static" / "offline-store.js").read_text(encoding="utf-8")
    assert "function watchTransaction(tx, reject)" in store
    assert "tx.onerror = fail;" in store
    assert "tx.onabort = fail;" in store
    for operation in ["async function all(store)", "async function get(store,id)", "async function put(store,value)", "async function del(store,id)"]:
        start = store.index(operation)
        end = store.find("\n  async function ", start + len(operation))
        if end < 0:
            end = store.find("\n  async function saveShotImage", start)
        assert "watchTransaction(tx,reject)" in store[start:end]


def test_offline_scene_image_and_metadata_are_saved_in_one_transaction():
    root = Path(__file__).resolve().parents[1]
    store = (root / "app" / "static" / "offline-store.js").read_text(encoding="utf-8")
    save_start = store.index("async function saveShotImage")
    save_end = store.index("async function getShotImage", save_start)
    save = store[save_start:save_end]
    assert "db.transaction(['shot_images', 'shots'], 'readwrite')" in save
    assert "tx.objectStore('shot_images').put(" in save
    assert "shots.put(" in save
    assert save.index("tx.objectStore('shot_images').put(") < save.index("tx.oncomplete = resolve;")
    assert save.index("shots.put(") < save.index("tx.oncomplete = resolve;")
    assert "const request = shots.get(shotId)" in save
    assert "request.onsuccess = () =>" in save
    assert "request.onerror = () => reject(request.error)" in save


def test_offline_scene_image_and_metadata_are_removed_in_one_transaction():
    root = Path(__file__).resolve().parents[1]
    store = (root / "app" / "static" / "offline-store.js").read_text(encoding="utf-8")
    start = store.index("async function removeShotImage")
    end = store.index("const id=", start)
    remove = store[start:end]
    assert "db.transaction(['shot_images', 'shots'], 'readwrite')" in remove
    assert "tx.objectStore('shot_images').delete(shotId)" in remove
    assert "tx.objectStore('shots').get(shotId)" in remove
    assert "tx.objectStore('shots').put(shot)" in remove
    assert "tx.oncomplete = resolve;" in remove


def test_offline_scene_delete_removes_scene_and_image_atomically():
    root = Path(__file__).resolve().parents[1]
    store = (root / "app" / "static" / "offline-store.js").read_text(encoding="utf-8")
    start = store.index("async function deleteShot")
    end = store.index("const id=", start)
    delete_shot = store[start:end]
    assert "db.transaction(['shot_images', 'shots'], 'readwrite')" in delete_shot
    assert "tx.objectStore('shot_images').delete(shotId)" in delete_shot
    assert "tx.objectStore('shots').delete(shotId)" in delete_shot
    assert "tx.oncomplete = resolve;" in delete_shot
    assert "await deleteShot(sid)" in store


def test_offline_scene_reordering_is_atomic_and_validated():
    root = Path(__file__).resolve().parents[1]
    store = (root / "app" / "static" / "offline-store.js").read_text(encoding="utf-8")
    start = store.index("async function reorderShots")
    end = store.index("async function deleteShot", start)
    reorder = store[start:end]
    assert "db.transaction('shots', 'readwrite')" in reorder
    assert "store.getAll()" in reorder
    assert "new Set(shotIds).size !== shots.length" in reorder
    assert "store.put({...byId.get(id), position})" in reorder
    assert "return reorderShots(m[1],body.shot_ids)" in store


def test_offline_project_deletion_cleans_all_related_stores_atomically():
    root = Path(__file__).resolve().parents[1]
    store = (root / "app" / "static" / "offline-store.js").read_text(encoding="utf-8")
    start = store.index("async function deleteProject")
    end = store.index("async function reorderShots", start)
    delete_project = store[start:end]
    assert "db.transaction(['projects', 'shots', 'shot_images', 'runs', 'jobs', 'project_media'], 'readwrite')" in delete_project
    for operation in ["projects.get(projectId)", "shots.getAll()", "runs.getAll()", "jobs.getAll()"]:
        assert operation in delete_project
    assert "shotIds.forEach(id => images.delete(id))" in delete_project
    assert "await deleteProject(m[1])" in store


def test_project_audio_tracks_are_saved_and_restored_from_indexeddb():
    root = Path(__file__).resolve().parents[1]
    store = (root / "app" / "static" / "offline-store.js").read_text(encoding="utf-8")
    start = store.index("async function saveProjectAudio")
    end = store.index("async function deleteProject", start)
    audio = store[start:end]
    assert "db.transaction(['projects', 'project_media'], 'readwrite')" in audio
    assert "file.type.startsWith('audio/')" in audio
    assert "file.size > 50 * 1024 * 1024" in audio
    assert "`${projectId}:${kind}`" in audio
    assert "async function getProjectAudio" in audio
    assert "async function removeProjectAudio" in audio
    assert "project_media" in store[store.index("async function deleteProject"):store.index("async function reorderShots")]
    assert "results.media.filter(item => item.project_id === projectId)" in store


def test_project_audio_is_restored_when_switching_projects():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert "async function restoreProjectAudio(projectId)" in app_js
    assert "await restoreProjectAudio(currentProject.id)" in app_js
    assert 'saveProjectAudio(currentProject.id,"music",file)' in app_js
    assert 'saveProjectAudio(currentProject.id,"voice",file)' in app_js
def test_project_list_exposes_confirmed_delete_action_and_empty_state():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert 'remove.textContent="Удалить проект"' in app_js
    assert 'method:"DELETE"' in app_js
    assert 'Удалить проект «${p.title}» вместе со всеми сценами и материалами?' in app_js
    assert 'if(!currentProject){' in app_js
    assert 'Создай проект, чтобы начать работу.' in app_js


def test_production_results_gallery_renders_generated_media_links():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    html = (root / "app" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="productionOutputs"' in html
    assert "function renderProductionOutputs(run)" in app_js
    assert 'document.createElement("video")' in app_js
    assert 'document.createElement("img")' in app_js
    assert 'outputs/${encodeURIComponent(task.id)}/${index}' in app_js
    assert "renderProductionOutputs(run)" in app_js

def test_production_output_proxy_enforces_limit_during_streaming():
    root = Path(__file__).resolve().parents[1]
    source = (root / "app" / "main.py").read_text(encoding="utf-8")
    start = source.index('async def production_output(')
    end = source.index('\n@app.get("/api/brain/config")', start)
    route = source[start:end]
    assert 'client.stream(' in route
    assert 'async for chunk in upstream.aiter_bytes()' in route
    assert 'len(body) + len(chunk) > max_bytes' in route
    assert route.index('len(body) + len(chunk) > max_bytes') < route.index('body.extend(chunk)')
    assert 'await client.get(f"{base}/view"' not in route


class _FakeComfyStream:
    def __init__(self, chunks, headers=None):
        self.chunks = chunks
        self.headers = headers or {"content-type": "video/mp4"}

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def raise_for_status(self):
        return None

    async def aiter_bytes(self):
        self.iteration_started = True
        for chunk in self.chunks:
            yield chunk


class _FakeComfyClient:
    def __init__(self, chunks, headers=None):
        self.stream_response = _FakeComfyStream(chunks, headers)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def stream(self, method, url, **kwargs):
        assert method == "GET"
        assert url == "http://comfy.test/view"
        assert kwargs["params"]["filename"] == "scene.mp4"
        return self.stream_response


def _production_output_fixture(client):
    project_id = client.get("/api/projects").json()[0]["id"]
    shot = client.get(f"/api/projects/{project_id}/shots").json()[0]
    payload = {
        "title": shot["title"], "prompt": shot["prompt"],
        "duration": shot["duration"], "aspect_ratio": shot["aspect_ratio"],
        "workflow": '{"6":{"inputs":{"text":"placeholder"}}}',
        "prompt_node_id": "6", "prompt_input_key": "text"
    }
    assert client.put(f"/api/shots/{shot['id']}", json=payload).status_code == 200
    run = client.post(f"/api/projects/{project_id}/production/start").json()
    task_id = run["tasks"][0]["id"]
    with main.db() as con:
        con.execute("UPDATE production_tasks SET outputs=? WHERE id=?",
                    ('[{"filename":"scene.mp4","subfolder":"","type":"output"}]', task_id))
    return run["id"], task_id


def test_production_output_rejects_control_characters_in_filename():
    with TestClient(main.app) as client:
        run_id, task_id = _production_output_fixture(client)
        with main.db() as con:
            con.execute(
                "UPDATE production_tasks SET outputs=? WHERE id=?",
                ('[{"filename":"scene.mp4\\r\\nX-Test: injected","subfolder":"","type":"output"}]', task_id)
            )
        response = client.get(f"/api/production/{run_id}/outputs/{task_id}/0")
        assert response.status_code == 502
        assert "небезопасное" in response.json()["detail"]


def test_production_output_proxy_streams_valid_media(monkeypatch):
    monkeypatch.setattr(main, "load_settings", lambda: ("http://comfy.test", ""))
    monkeypatch.setattr(
        main.httpx, "AsyncClient",
        lambda **kwargs: _FakeComfyClient([b"video-", b"payload"])
    )
    with TestClient(main.app) as client:
        run_id, task_id = _production_output_fixture(client)
        response = client.get(f"/api/production/{run_id}/outputs/{task_id}/0")
        assert response.status_code == 200
        assert response.content == b"video-payload"
        assert response.headers["content-type"] == "video/mp4"
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-content-type-options"] == "nosniff"


def test_production_output_ignores_untrusted_upstream_content_type(monkeypatch):
    monkeypatch.setattr(main, "load_settings", lambda: ("http://comfy.test", ""))
    monkeypatch.setattr(
        main.httpx, "AsyncClient",
        lambda **kwargs: _FakeComfyClient([b"video-payload"], {"content-type": "text/html"})
    )
    with TestClient(main.app) as client:
        run_id, task_id = _production_output_fixture(client)
        response = client.get(f"/api/production/{run_id}/outputs/{task_id}/0")
        assert response.status_code == 200
        assert response.headers["content-type"] == "video/mp4"
        assert response.headers["x-content-type-options"] == "nosniff"


def test_production_output_proxy_rejects_oversized_stream(monkeypatch):
    monkeypatch.setattr(main, "load_settings", lambda: ("http://comfy.test", ""))
    monkeypatch.setattr(
        main.httpx, "AsyncClient",
        lambda **kwargs: _FakeComfyClient([b"123456", b"789012"])
    )
    monkeypatch.setattr(main, "PRODUCTION_OUTPUT_MAX_BYTES", 10, raising=False)
    with TestClient(main.app) as client:
        run_id, task_id = _production_output_fixture(client)
        response = client.get(f"/api/production/{run_id}/outputs/{task_id}/0")
        assert response.status_code == 413
        assert "лимит 200 МБ" in response.json()["detail"]


def test_production_output_proxy_rejects_large_content_length_before_reading(monkeypatch):
    monkeypatch.setattr(main, "load_settings", lambda: ("http://comfy.test", ""))
    fake = _FakeComfyClient(
        [b"should-not-be-read"],
        {"content-type": "video/mp4", "content-length": "11"}
    )
    monkeypatch.setattr(main.httpx, "AsyncClient", lambda **kwargs: fake)
    monkeypatch.setattr(main, "PRODUCTION_OUTPUT_MAX_BYTES", 10, raising=False)
    with TestClient(main.app) as client:
        run_id, task_id = _production_output_fixture(client)
        response = client.get(f"/api/production/{run_id}/outputs/{task_id}/0")
        assert response.status_code == 413
        assert not getattr(fake.stream_response, "iteration_started", False)

def test_production_output_rejects_unhashable_file_type(monkeypatch):
    with TestClient(main.app) as client:
        run_id, task_id = _production_output_fixture(client)
        with main.db() as con:
            con.execute(
                "UPDATE production_tasks SET outputs=? WHERE id=?",
                ('[{"filename":"scene.mp4","subfolder":"","type":[]}]', task_id)
            )
        response = client.get(f"/api/production/{run_id}/outputs/{task_id}/0")
        assert response.status_code == 502
        assert "недопустимый путь" in response.json()["detail"]


def test_production_output_rejects_control_characters_in_subfolder():
    with TestClient(main.app) as client:
        run_id, task_id = _production_output_fixture(client)
        with main.db() as con:
            con.execute(
                "UPDATE production_tasks SET outputs=? WHERE id=?",
                (__import__("json").dumps([{"filename": "scene.mp4", "subfolder": "safe\r\nX-Test: injected", "type": "output"}]), task_id)
            )
        response = client.get(f"/api/production/{run_id}/outputs/{task_id}/0")
        assert response.status_code == 502
        assert "недопустимый путь" in response.json()["detail"]

