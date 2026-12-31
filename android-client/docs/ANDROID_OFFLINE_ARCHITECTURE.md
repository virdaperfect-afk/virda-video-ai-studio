# Virda Video AI — Android offline architecture

## Product contract
- Android phone is the primary client and may be the only compute device in offline mode.
- After the first successful load, the PWA shell, project data, scene prompts, uploaded keyframes and per-project audio tracks remain usable without internet.
- A queued render is never labelled as a generated video. Without a local video engine, a production task stays `waiting_engine`.
- Model weights are downloaded only as an explicit setup step. They are not bundled in the source repository.

## Implemented
1. **PWA shell:** HTML, CSS, JavaScript and manifest are cached by a versioned Service Worker. API responses are deliberately excluded from cache to prevent stale status data.
2. **Local data:** IndexedDB stores projects, scenes, uploaded scene keyframes and per-project music/voiceover blobs. Project deletion removes its related local scenes, images, audio and queued metadata in one transaction. This local browser store is separate from the FastAPI/SQLite backend.
3. **Keyframe media:** JPEG, PNG and WebP images are validated and stored per scene, with a 12 MB per-image limit.
4. **Offline animatic export:** browser Canvas + MediaRecorder produce 1280×720, 24 fps WebM with slow pan/zoom and scene title overlays. Scenes without keyframes get title-card backgrounds. Music and voiceover can be mixed as separate tracks with independent gain and start offset. Maximum length per export is 180 seconds.
5. **Local text brain:** FastAPI can call an OpenAI-compatible llama.cpp server on `127.0.0.1`; remote hosts and cloud fallback are rejected.
6. **Director backend:** the SQLite-backed ComfyUI queue persists task state, detects explicit ComfyUI failures and marks overdue jobs failed rather than leaving them running forever.
7. **Automate Bridge:** authenticated local queue with a narrow allowlist (`notify`, `open_url`, `launch_app`, `device_info`), lease recovery and queue expiry.

## Not implemented yet
- Neural text-to-video or local video diffusion on the POCO M6 Pro.
- MP4/H.264 export, per-clip audio editing and a full nonlinear multi-track editing timeline. Current audio mixdown is limited to one music and one voiceover track for the exported WebM.
- Native APK packaging, Android foreground service, WorkManager integration and persistent background rendering.
- A configured ComfyUI installation, compatible workflows and GPU/accelerator resources.
- Remote ChatGPT-to-phone control. This requires a separate authenticated HTTPS relay and an explicitly connected callable tool; the local Bridge alone cannot expose phone localhost to ChatGPT.

## Device and quality constraints
The POCO M6 Pro 4G profile records a Helio G99-Ultra and Mali-G57 MC2. The project does not claim that cinema-grade diffusion video generation is practical on this device. Local script planning and lightweight video editing/export are distinct workloads; actual latency, temperature and memory use must be measured on the phone.

A production native app should use Kotlin/Jetpack Compose, Room, MediaStore/SAF and a foreground service for long-running work, with thermal/battery safeguards. The current PWA is not a native APK.
