# POCO M6 Pro 4G — confirmed offline device profile

## Confirmed from the user's Android system screenshot

- Model code: `2312FPCA6G`
- SoC: MediaTek Helio G99-Ultra (8 cores, up to 2.2 GHz)
- RAM: **12 GB physical** + **4 GB storage-based memory extension**
- Internal storage: 512 GB total, 356 GB free at the time of the screenshot
- Android: 14
- OS build: `1.0.10.0.UNFMIXM`
- GPU family: ARM Mali-G57 MC2

The 4 GB memory extension is not physical RAM and must not be included in the model memory budget. Free storage can change over time.

## Practical offline target

This phone can host the Virda app, local project database, compact quantized language model, lightweight offline TTS, and video editing/compositing. Neural diffusion video generation at cinema quality is not a practical target for the Helio G99-Ultra / Mali-G57 MC2.

Recommended initial profile:

- Balanced mode by default.
- Start with a 1B–1.5B instruct LLM in 4-bit quantization; benchmark before trying larger models.
- Keep at least 3 GB of physical RAM headroom where possible.
- Run only one memory-intensive task at a time.
- Prefer CPU inference initially; only enable GPU acceleration after a runtime-specific benchmark.
- Pause or reduce work under thermal pressure or low battery.
- Persist task state before work begins so Android process termination does not lose project progress.
- Offline mode must have no cloud fallback or network model calls.
- Keep at least 20 GB of storage free for model files, temporary renders, and exports.

## Capabilities

| Feature | Target on this device |
|---|---|
| Projects, scripts, shot lists, SQLite memory | Supported |
| Small local LLM | Supported after benchmark |
| Compact offline TTS | Candidate; benchmark required |
| Video editing, subtitles, compositing, export | Supported with resolution/codec limits |
| Still-image diffusion | Experimental, not part of baseline |
| Diffusion-based video generation | Not a practical target |

## Acceptance tests

1. Launch and edit projects in airplane mode.
2. Force-stop and relaunch; verify persisted tasks and projects.
3. Measure LLM peak RAM, first-token latency, and sustained thermal behavior.
4. Verify offline TTS and audio export.
5. Assemble a short video from local assets and export it.
6. Audit network calls to ensure Offline Mode never falls back to cloud.
