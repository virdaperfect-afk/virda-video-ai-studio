# Virda Video AI Studio

Android-first офлайн-студия для разработки сценариев, подготовки сцен и сборки аниматиков на телефоне. Целевое устройство проекта — POCO M6 Pro 4G.

## Реализовано
- PWA-интерфейс с Service Worker и локальным хранилищем проектов и сцен в IndexedDB.
- Режиссёр сценарного плана через локальный OpenAI-compatible сервер llama.cpp; облачный fallback отключён.
- Загрузка ключевых кадров для каждой сцены: JPEG, PNG или WebP, до 12 МБ на изображение.
- Офлайн-сборка видеоролика из сцен и ключевых кадров: 1280×720, 24 кадра/с, плавное панорамирование/приближение и титры.
- Экспорт WebM прямо в браузере через MediaRecorder; один экспорт ограничен 3 минутами.
- Две независимые аудиодорожки из локальных файлов — музыка и озвучка: отдельная громкость и старт каждой дорожки, сведение через Web Audio API в WebM.
- FastAPI + SQLite backend, локальный защищённый Bridge для Automate и последовательная очередь задач ComfyUI.
- Автоматические тесты backend, Bridge, локального профиля и проверка синтаксиса JavaScript в GitHub Actions.

## Режимы работы
- **Полностью офлайн** — проекты, сцены и ключевые кадры хранятся в IndexedDB браузера; сетевые запросы к backend для проектных данных не выполняются.
- **Локальный сервер** — приложение обращается к FastAPI, запущенному на этом же телефоне. Если сервер перестаёт отвечать, интерфейс автоматически возвращается в безопасный офлайн-режим.
- Ни один из режимов не включает облачный fallback для локального текстового мозга.

Выбор режима находится в разделе «Настройки». По умолчанию включён полностью офлайн-режим.

## Запуск в Termux
Проект размещается в `~/virda-video-ai-studio`. Для запуска backend:
```bash
cd ~/virda-video-ai-studio/android-client
bash scripts/start_virda_termux.sh
```
Открой `http://127.0.0.1:8000` в браузере телефона.

Для установки локального текстового мозга (однократная сборка и скачивание модели):
```bash
cd ~/virda-video-ai-studio/android-client
bash scripts/install_llama_termux.sh
bash scripts/download_qwen_model.sh
bash scripts/start_local_brain.sh
```
Подробности: [LOCAL_BRAIN_ANDROID.md](docs/LOCAL_BRAIN_ANDROID.md). После загрузки модели запросы сценарного планирования отправляются только на loopback-адрес телефона.

## Как собрать видеоролик
1. Создай проект и добавь сцены.
2. Для каждой сцены прикрепи ключевой кадр (необязательно, но желательно).
3. Нажми «Собрать видео из кадров».
4. Оставь вкладку открытой до завершения экспорта; браузер кодирует кадры в реальном времени.
5. Сохрани полученный файл WebM.

Сцены без изображения оформляются как графические титульные карточки. Экспортёр не создаёт новое видео нейросетью и не добавляет звуковую дорожку.

## Текущие ограничения
- Это рабочая PWA-студия и сборщик аниматиков, а не готовый text-to-video генератор.
- На Helio G99-Ultra практическая локальная диффузионная генерация видео не заявлена.
- Видеомонтаж в браузере экспортирует WebM; можно добавить отдельные дорожки музыки и озвучки из готовых аудиофайлов. Запись голоса с микрофона доступна через браузерную кнопку записи (требуется разрешение на микрофон и HTTPS либо localhost). Поклиповой монтаж аудио, MP4 и полноценный профессиональный таймлайн пока не реализованы.
- Генерация ComfyUI требует отдельно установленного и настроенного ComfyUI с доступной вычислительной мощностью и подходящим workflow.
- Нативный APK, Android foreground service и полноценное фоновое выполнение долгого рендера пока не собраны.
- Локальный Automate Bridge принимает только разрешённые действия и слушает loopback. Сам по себе он не даёт ChatGPT доступ к телефону: для внешнего управления требуется отдельный HTTPS relay и подключённый вызываемый инструмент. Порт 8000 телефона не нужно публиковать в интернете.

## Безопасность
Не добавляй `.env`, `VIRDA_BRIDGE_TOKEN`, API-ключи, модели или личные данные в публичный GitHub-репозиторий. Bridge должен оставаться привязанным к `127.0.0.1`. Для ComfyUI проверяй адрес и API-ключ отдельно.

## Лицензии
Код проекта распространяется по MIT. llama.cpp, Qwen, ComfyUI, Wan и дополнительные модели/узлы имеют отдельные лицензии и условия. Перед распространением или коммерческим использованием проверяй лицензию каждого компонента.


### Scene transitions
Each scene can choose a hard cut or a short crossfade into the next scene. The setting is stored with the project and works in offline WebM export. Crossfades are capped at 1.2 seconds; this is a lightweight keyframe transition, not a full nonlinear editor.


### Soundtrack controls
The offline WebM export supports two independent audio files: a looping music track and a voiceover/dialogue track. Each has its own 0–100% gain and start offset in seconds. Both are mixed into the exported WebM. In-app microphone recording is supported in compatible browsers with microphone permission (secure context: HTTPS or localhost). Per-clip audio editing is not yet implemented.
