/* Offline keyframe-to-video renderer. Uses only browser canvas and MediaRecorder. */
(() => {
  const WIDTH = 1280, HEIGHT = 720, FPS = 24;
  const MAX_TOTAL_SECONDS = 180, BITRATE = 2500000;

  function supportedMimeType() {
    if (!window.MediaRecorder) return null;
    const candidates = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'];
    return candidates.find(type => MediaRecorder.isTypeSupported(type)) || null;
  }

  function wrapText(ctx, text, x, y, maxWidth, lineHeight, maxLines = 3) {
    const words = String(text || '').split(/\s+/);
    let line = '', lines = 0;
    for (const word of words) {
      const next = line ? line + ' ' + word : word;
      if (ctx.measureText(next).width > maxWidth && line) {
        ctx.fillText(line, x, y + lines * lineHeight);
        line = word;
        lines += 1;
        if (lines >= maxLines) break;
      } else line = next;
    }
    if (line && lines < maxLines) ctx.fillText(line, x, y + lines * lineHeight);
  }

  function drawFrame(ctx, scene, bitmap, index, total, progress) {
    const w = WIDTH, h = HEIGHT;
    ctx.fillStyle = '#10121b'; ctx.fillRect(0, 0, w, h);
    if (bitmap) {
      const cover = Math.max(w / bitmap.width, h / bitmap.height);
      const zoom = 1 + 0.075 * progress;
      const dw = bitmap.width * cover * zoom, dh = bitmap.height * cover * zoom;
      const pan = (zoom - 1) * w * 0.28;
      ctx.drawImage(bitmap, (w - dw) / 2 - pan, (h - dh) / 2, dw, dh);
    } else {
      const bg = ctx.createLinearGradient(0, 0, w, h);
      bg.addColorStop(0, '#23213f'); bg.addColorStop(1, '#12313b');
      ctx.fillStyle = bg; ctx.fillRect(0, 0, w, h);
      ctx.strokeStyle = 'rgba(190,175,255,.28)'; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(w * .77, h * .35, 155 + progress * 18, 0, Math.PI * 2); ctx.stroke();
    }
    const shade = ctx.createLinearGradient(0, h * .48, 0, h);
    shade.addColorStop(0, 'rgba(5,7,14,0)'); shade.addColorStop(1, 'rgba(5,7,14,.9)');
    ctx.fillStyle = shade; ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = '#bdb0ff'; ctx.font = '700 18px system-ui, sans-serif';
    ctx.fillText('VIRDA  /  СЦЕНА ' + String(index + 1).padStart(2, '0') + ' ИЗ ' + String(total).padStart(2, '0'), 72, h - 140);
    ctx.fillStyle = '#fff'; ctx.font = '700 46px system-ui, sans-serif';
    wrapText(ctx, scene.title || 'Без названия', 72, h - 82, w - 144, 54, 2);
    ctx.fillStyle = 'rgba(255,255,255,.82)'; ctx.font = '20px system-ui, sans-serif';
    const prompt = String(scene.prompt || '').replace(/\s+/g, ' ').slice(0, 180);
    if (prompt) wrapText(ctx, prompt, 72, h - 24, w - 144, 26, 1);
    ctx.fillStyle = 'rgba(255,255,255,.28)'; ctx.fillRect(72, 30, w - 144, 3);
    ctx.fillStyle = '#b7a5ff'; ctx.fillRect(72, 30, (w - 144) * Math.max(0, Math.min(1, progress)), 3);
  }

  async function render(shots, onProgress = () => {}) {
    if (!Array.isArray(shots) || !shots.length) throw new Error('В проекте пока нет сцен.');
    if (!HTMLCanvasElement.prototype.captureStream || !window.MediaRecorder)
      throw new Error('Этот браузер не поддерживает автономный видеорендер. Открой Virda в Chrome на Android.');
    const mimeType = supportedMimeType();
    if (!mimeType) throw new Error('Браузер не поддерживает кодирование WebM (VP8/VP9).');
    const durations = shots.map(s => Math.max(1, Math.min(60, Number(s.duration) || 5)));
    const totalSeconds = durations.reduce((a, b) => a + b, 0);
    if (totalSeconds > MAX_TOTAL_SECONDS)
      throw new Error('Один экспорт ограничен 3 минутами. Раздели фильм на несколько частей.');

    const canvas = document.createElement('canvas');
    canvas.width = WIDTH; canvas.height = HEIGHT;
    const ctx = canvas.getContext('2d', {alpha: false});
    if (!ctx) throw new Error('Не удалось создать видеокадр на устройстве.');
    const stream = canvas.captureStream(FPS);
    let recorder;
    try { recorder = new MediaRecorder(stream, {mimeType, videoBitsPerSecond: BITRATE}); }
    catch (error) {
      stream.getTracks().forEach(track => track.stop());
      throw new Error('Не удалось запустить видеокодер: ' + (error.message || error));
    }

    const chunks = [], bitmaps = [];
    let failure = null, stopResolve, stopReject;
    const stopped = new Promise((resolve, reject) => { stopResolve = resolve; stopReject = reject; });
    recorder.ondataavailable = event => { if (event.data && event.data.size) chunks.push(event.data); };
    recorder.onerror = event => { failure = event.error || new Error('Ошибка видеокодера'); stopReject(failure); };
    recorder.onstop = () => stopResolve();
    const start = performance.now();
    let lastProgress = 0;

    try {
      recorder.start(1000);
      for (let i = 0; i < shots.length; i++) {
        const shot = shots[i];
        let bitmap = null;
        if (shot.image_blob) {
          try { bitmap = await createImageBitmap(shot.image_blob); bitmaps.push(bitmap); } catch (_) {}
        }
        const sceneMs = durations[i] * 1000, sceneStart = performance.now();
        while (performance.now() - sceneStart < sceneMs) {
          if (failure) throw failure;
          const elapsed = Math.min(sceneMs, performance.now() - sceneStart);
          drawFrame(ctx, shot, bitmap, i, shots.length, elapsed / sceneMs);
          const overall = (durations.slice(0, i).reduce((a, b) => a + b, 0) + elapsed / 1000) / totalSeconds;
          if (overall - lastProgress >= 0.01) {
            lastProgress = overall;
            onProgress(Math.round(overall * 100), Math.round((performance.now() - start) / 1000));
          }
          await new Promise(resolve => requestAnimationFrame(resolve));
        }
      }
      recorder.stop();
      await stopped;
      if (failure) throw failure;
      const blob = new Blob(chunks, {type: mimeType});
      if (!blob.size) throw new Error('Видеокодер не вернул файл.');
      onProgress(100, Math.round((performance.now() - start) / 1000));
      return blob;
    } catch (error) {
      if (recorder.state !== 'inactive') { try { recorder.stop(); } catch (_) {} }
      try { await stopped; } catch (_) {}
      throw error;
    } finally {
      bitmaps.forEach(bitmap => { if (bitmap.close) bitmap.close(); });
      stream.getTracks().forEach(track => track.stop());
    }
  }

  window.VirdaMediaExport = {render, width: WIDTH, height: HEIGHT, maxSeconds: MAX_TOTAL_SECONDS};
})();
