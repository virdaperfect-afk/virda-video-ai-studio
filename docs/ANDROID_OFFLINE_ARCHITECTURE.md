# Virda Video AI — Android-only offline architecture

## Product contract

- Android phone is the only compute device; no PC, cloud GPU, or network dependency is assumed.
- App shell and project data must remain usable after the first successful install/load.
- Never label a queued scene as generated. If no compatible on-device model runtime is installed, show `waiting_engine`.
- Model downloads are an explicit one-time setup step while online. Model weights are not bundled in this source archive.

## Layers

1. **Android UI / PWA shell** — cached HTML, CSS, JS and manifest; service worker serves the app shell offline.
2. **Local data** — IndexedDB stores projects, shots, runs, jobs and settings on the device. SQLite/FastAPI remains a development/server adapter, not a requirement for offline project editing.
3. **Director orchestration** — deterministic local task queue, resumable state, retries only for recoverable runtime errors, cancellation and progress reporting.
4. **On-device inference adapters (planned)** — explicit adapters with capability discovery; no hard-coded assumption that every phone supports every model.
   - LLM: llama.cpp Android / GGUF quantized model for script, dialogue and shot prompts.
   - Image: Android-compatible LiteRT/ONNX/NCNN pipeline selected only after device benchmark.
   - TTS: local Android TTS or bundled offline voice model.
   - Video: experimental short-clip adapter; diffusion video models are not assumed to fit Android RAM/VRAM.
   - Editing: MediaCodec for encode/decode, FFmpeg where legally and technically packaged.
5. **Resource governor** — checks RAM/storage, model size, ABI, GPU/NPU capability, battery and thermal state; selects quality preset and pauses on thermal pressure.

## Quality presets

- **Fast draft:** low resolution, short duration, quantized LLM, low-cost image generation.
- **Balanced:** medium resolution and short clips; default only if device benchmark passes.
- **Cinema attempt:** highest supported settings on the actual device; may be unavailable on many phones. Never silently fall back while claiming cinema quality.

## Current implementation status

Implemented in this revision:
- Offline app-shell cache with versioned service worker; API status responses are excluded from cache.
- IndexedDB local project/scene store and offline CRUD.
- Keyframe storage in IndexedDB (JPEG/PNG/WebP, 12 MB per scene).
- Browser-side 1280×720 WebM animatic export with slow pan/zoom and scene titles; no network or cloud GPU is needed for this export.
- Local production-plan records; tasks remain `waiting_engine` until a real local video adapter exists.
- UI clearly identifies the missing local video engine.

Not yet implemented:
- AI video diffusion or text-to-video generation on the phone.
- Audio mixing, voiceover, subtitles and MP4 encoding in the offline browser exporter.
- Native APK packaging and Android foreground service / WorkManager integration.
- Bundled or downloadable on-device LLM, image, video and TTS model runtimes.
- Real local video diffusion generation, character consistency and automatic final export.

## Android production requirements

A production APK should use Kotlin + Jetpack Compose, Room, WorkManager, foreground service for long renders, MediaStore/SAF for output files, and JNI/NDK or supported inference runtimes. WorkManager alone is not suitable for an uninterrupted long GPU render; foreground execution and thermal/battery safeguards are required. The PWA in this repository is an offline-capable prototype, not a native APK.

## Device benchmark gate

Before enabling an inference adapter, collect device model, Android version, ABI, available RAM/storage, supported delegates, and thermal state. Run a small benchmark and record latency, peak memory, energy use and output quality. Do not select a model by marketing name alone.
