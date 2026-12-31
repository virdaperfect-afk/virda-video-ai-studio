/* Offline keyframe-to-video renderer. Uses only browser canvas and MediaRecorder. */
(() => {
  const WIDTH = 1280, HEIGHT = 720, FPS = 24;
  const MAX_TOTAL_SECONDS = 180, BITRATE = 2500000;
  const MAX_IMAGE_PIXELS = 16 * 1024 * 1024;
  const MAX_OUTPUT_BYTES = 250 * 1024 * 1024;
  function supportedMimeType() {
    if (!window.MediaRecorder) return null;
    const candidates = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'];
    return candidates.find(type => MediaRecorder.isTypeSupported(type)) || null;
  }
  function wrapText(ctx, text, x, y, maxWidth, lineHeight, maxLines = 3) {
    const words = String(text || '').split(/\s+/); let line = '', lines = 0;
    for (const word of words) {
      const next = line ? line + ' ' + word : word;
      if (ctx.measureText(next).width > maxWidth && line) {
        ctx.fillText(line, x, y + lines * lineHeight); line = word; lines += 1;
        if (lines >= maxLines) break;
      } else line = next;
    }
    if (line && lines < maxLines) ctx.fillText(line, x, y + lines * lineHeight);
  }
  function waitForFrame(signal) {
    if (signal?.aborted) return Promise.reject(new Error('Экспорт отменён.'));
    return new Promise((resolve, reject) => {
      let frameId = null;
      const cleanup = () => {
        if (frameId !== null) cancelAnimationFrame(frameId);
        signal?.removeEventListener('abort', onAbort);
      };
      const onAbort = () => {
        cleanup();
        reject(new Error('Экспорт отменён.'));
      };
      signal?.addEventListener('abort', onAbort, {once:true});
      frameId = requestAnimationFrame(() => {
        frameId = null;
        signal?.removeEventListener('abort', onAbort);
        resolve();
      });
    });
  }
  function drawFrame(ctx, scene, bitmap, index, total, progress, w, h) {
    ctx.fillStyle = '#10121b'; ctx.fillRect(0, 0, w, h);
    if (bitmap) {
      const cover = Math.max(w / bitmap.width, h / bitmap.height), zoom = 1 + .075 * progress;
      const dw = bitmap.width * cover * zoom, dh = bitmap.height * cover * zoom;
      ctx.drawImage(bitmap, (w - dw) / 2 - (zoom - 1) * w * .28, (h - dh) / 2, dw, dh);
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
    const subtitle = String(scene.subtitle || '').trim().slice(0, 500);
    if (subtitle) {
      ctx.font = '600 30px system-ui, sans-serif';
      const words = subtitle.split(/\s+/); let line = '', lines = [];
      for (const word of words) {
        const candidate = line ? line + ' ' + word : word;
        if (ctx.measureText(candidate).width > w - 180 && line) { lines.push(line); line = word; }
        else line = candidate;
        if (lines.length === 2) break;
      }
      if (line && lines.length < 3) lines.push(line);
      lines = lines.slice(0, 3);
      const boxHeight = lines.length * 38 + 28, boxY = h - 245 - boxHeight;
      ctx.fillStyle = 'rgba(0,0,0,.72)';
      ctx.fillRect(72, boxY, w - 144, boxHeight);
      ctx.fillStyle = '#fff'; ctx.font = '600 30px system-ui, sans-serif'; ctx.textAlign = 'center';
      lines.forEach((text, lineIndex) => ctx.fillText(text, w / 2, boxY + 42 + lineIndex * 38, w - 180));
      ctx.textAlign = 'start';
    }
    ctx.fillStyle = 'rgba(255,255,255,.82)'; ctx.font = '20px system-ui, sans-serif';
    const prompt = String(scene.prompt || '').replace(/\s+/g, ' ').slice(0, 180);
    if (prompt) wrapText(ctx, prompt, 72, h - 24, w - 144, 26, 1);
    ctx.fillStyle = 'rgba(255,255,255,.28)'; ctx.fillRect(72, 30, w - 144, 3);
    ctx.fillStyle = '#b7a5ff'; ctx.fillRect(72, 30, (w - 144) * Math.max(0, Math.min(1, progress)), 3);
  }
  async function render(shots, onProgress = () => {}, soundtrack = null, audioSettings = {}, signal = null, aspectRatio = '16:9') {
    if (signal?.aborted) throw new Error('Экспорт отменён.');
    if (!Array.isArray(shots) || !shots.length) throw new Error('В проекте пока нет сцен.');
    if (!HTMLCanvasElement.prototype.captureStream || !window.MediaRecorder)
      throw new Error('Этот браузер не поддерживает автономный видеорендер. Открой Virda в Chrome на Android.');
    const mimeType = supportedMimeType();
    if (!mimeType) throw new Error('Браузер не поддерживает кодирование WebM (VP8/VP9).');
    const durations = shots.map(s => Math.max(1, Math.min(60, Number(s.duration) || 5)));
    const totalSeconds = durations.reduce((a, b) => a + b, 0);
    if (totalSeconds > MAX_TOTAL_SECONDS) throw new Error('Один экспорт ограничен 3 минутами. Раздели фильм на несколько частей.');
    const dimensions = aspectRatio === '9:16' ? [720,1280] : aspectRatio === '1:1' ? [900,900] : [1280,720];
    const audioFiles = soundtrack && (soundtrack.music || soundtrack.voice)
      ? [{key:"music",file:soundtrack.music},{key:"voice",file:soundtrack.voice}]
      : [{key:"music",file:soundtrack}];
    const activeAudioFiles = audioFiles.filter(item => item.file);
    const maxAudioTrackBytes = 50 * 1024 * 1024;
    const maxTotalAudioBytes = 80 * 1024 * 1024;
    const totalAudioBytes = activeAudioFiles.reduce((sum, item) => sum + (Number(item.file.size) || 0), 0);
    for (const item of activeAudioFiles) {
      if ((Number(item.file.size) || 0) > maxAudioTrackBytes)
        throw new Error('Аудиодорожка «' + (item.key === 'music' ? 'Музыка' : 'Голос') + '» превышает 50 МБ. Уменьши размер файла.');
    }
    if (totalAudioBytes > maxTotalAudioBytes)
      throw new Error('Общий размер аудиодорожек превышает 80 МБ. Уменьши размер файлов.');
    for (const item of activeAudioFiles) {
      const settings = audioSettings[item.key] || (item.key === "music" ? audioSettings : {});
      const startOffset = Math.max(0, Number(settings.startOffset) || 0);
      if (startOffset >= totalSeconds)
        throw new Error('Начало дорожки «' + (item.key === 'music' ? 'Музыка' : 'Голос') + '» должно быть раньше окончания фильма.');
    }
    const [width,height] = dimensions;
    const canvas = document.createElement('canvas');
    canvas.width = width; canvas.height = height;
    const ctx = canvas.getContext('2d', {alpha: false});
    if (!ctx) throw new Error('Не удалось создать видеокадр на устройстве.');
    const stream = canvas.captureStream(FPS);
    let audioContext = null;
    const audioSources = [];
    if (activeAudioFiles.length) {
      try {
        const AudioContextClass = window.AudioContext || window.webkitAudioContext;
        if (!AudioContextClass) throw new Error('Web Audio API недоступен в этом браузере.');
        audioContext = new AudioContextClass();
        const destination = audioContext.createMediaStreamDestination();
        const maxDecodedAudioBytes = 160 * 1024 * 1024;
        let decodedAudioBytes = 0;
        for (const item of activeAudioFiles) {
          if (signal?.aborted) throw new Error('Экспорт отменён.');
          const settings = audioSettings[item.key] || (item.key === "music" ? audioSettings : {});
          const audioData = await item.file.arrayBuffer();
          if (signal?.aborted) throw new Error('Экспорт отменён.');
          const audioBuffer = await audioContext.decodeAudioData(audioData);
          decodedAudioBytes += audioBuffer.length * audioBuffer.numberOfChannels * 4;
          if (decodedAudioBytes > maxDecodedAudioBytes)
            throw new Error('Распакованные аудиодорожки превышают 160 МБ. Используй более короткие или менее качественные аудиофайлы.');
          if (signal?.aborted) throw new Error('Экспорт отменён.');
          const source = audioContext.createBufferSource();
          source.buffer = audioBuffer;
          source.loop = item.key === "music";
          const gain = audioContext.createGain();
          gain.gain.value = Math.max(0, Math.min(1, Number(settings.volume ?? (item.key === "music" ? 70 : 100)) / 100));
          source.connect(gain);
          gain.connect(destination);
          audioSources.push({source, startOffset:Math.max(0,Math.min(totalSeconds,Number(settings.startOffset)||0))});
        }
        stream.addTrack(destination.stream.getAudioTracks()[0]);
        await audioContext.resume();
        if (signal?.aborted) throw new Error('Экспорт отменён.');
      } catch (error) {
        audioSources.forEach(({source})=>{try{source.stop()}catch(_){}});
        stream.getTracks().forEach(track => track.stop());
        if (audioContext) await audioContext.close().catch(() => {});
        if (signal?.aborted) throw new Error('Экспорт отменён.');
        throw new Error('Не удалось подготовить аудиодорожки: ' + (error.message || error));
      }
    }
    let recorder;
    try { recorder = new MediaRecorder(stream, {mimeType, videoBitsPerSecond: BITRATE}); }
    catch (error) {
      stream.getTracks().forEach(track => track.stop());
      if (audioContext) await audioContext.close().catch(() => {});
      throw new Error('Не удалось запустить видеокодер: ' + (error.message || error));
    }
    const chunks = [], bitmaps = [];
    let recordedBytes = 0, outputBlob = null;
    let failure = null, stopResolve;
    const stopped = new Promise(resolve => { stopResolve = resolve; });
    let recorderStarted = false;
    recorder.ondataavailable = event => {
      if (failure || !event.data || !event.data.size) return;
      recordedBytes += event.data.size;
      if (recordedBytes > MAX_OUTPUT_BYTES) {
        failure = new Error('Готовый файл превысил 250 МБ. Экспорт остановлен, чтобы освободить память. Уменьши длительность или разрешение.');
        if (recorder.state !== 'inactive') recorder.stop();
        return;
      }
      chunks.push(event.data);
    };
    recorder.onerror = event => {
      failure = event.error || new Error('Ошибка видеокодера');
      // MediaRecorder emits dataavailable and then stop after an error; resolve there
      // so the render loop can observe failure without an early unhandled rejection.
    };
    recorder.onstop = () => stopResolve();
    const start = performance.now(); let lastProgress = 0;
    try {
      if (signal?.aborted) throw new Error('Экспорт отменён.');
      recorder.start(1000);
      recorderStarted = true;
      if (signal?.aborted) throw new Error('Экспорт отменён.');
      for (const {source,startOffset} of audioSources) {
        if (signal?.aborted) throw new Error('Экспорт отменён.');
        source.start(audioContext.currentTime+startOffset);
      }
      for (let i = 0; i < shots.length; i++) {
        if (signal?.aborted) throw new Error('Экспорт отменён.');
        const shot = shots[i]; let bitmap = null;
        if (shot.image_blob) {
          try {
            bitmap = await createImageBitmap(shot.image_blob);
            if (bitmap.width * bitmap.height > MAX_IMAGE_PIXELS) {
              bitmap.close(); bitmap = null;
              throw new Error('Изображение превышает безопасный предел 16 мегапикселей. Уменьши его размер.');
            }
            bitmaps.push(bitmap);
          } catch (error) { throw new Error('Не удалось открыть изображение сцены «' + (shot.title || (i + 1)) + '»: ' + (error.message || error)); }
          if (signal?.aborted) throw new Error('Экспорт отменён.');
        }
        const sceneMs = durations[i] * 1000, sceneStart = performance.now();
        const transitionMs = i > 0 && shot.transition === 'fade' ? Math.min(1200, sceneMs * .3) : 0;
        let previousBitmap = null;
        if (transitionMs > 0 && shots[i - 1].image_blob) {
          try {
            previousBitmap = await createImageBitmap(shots[i - 1].image_blob);
            if (previousBitmap.width * previousBitmap.height > MAX_IMAGE_PIXELS) {
              previousBitmap.close(); previousBitmap = null;
              throw new Error('Изображение превышает безопасный предел 16 мегапикселей. Уменьши его размер.');
            }
            bitmaps.push(previousBitmap);
          } catch (error) { throw new Error('Не удалось подготовить изображение для перехода перед сценой «' + (shot.title || (i + 1)) + '»: ' + (error.message || error)); }
        }
        if (signal?.aborted) throw new Error('Экспорт отменён.');
        while (performance.now() - sceneStart < sceneMs) {
          if (signal?.aborted) throw new Error('Экспорт отменён.');
          if (failure) throw failure;
          const elapsed = Math.min(sceneMs, performance.now() - sceneStart);
          drawFrame(ctx, shot, bitmap, i, shots.length, elapsed / sceneMs, width, height);
          if (previousBitmap && elapsed < transitionMs) {
            ctx.save(); ctx.globalAlpha = 1 - elapsed / transitionMs;
            drawFrame(ctx, shots[i - 1], previousBitmap, i - 1, shots.length, 1, width, height);
            ctx.restore();
          }
          const overall = (durations.slice(0, i).reduce((a, b) => a + b, 0) + elapsed / 1000) / totalSeconds;
          if (overall - lastProgress >= .01) {
            lastProgress = overall;
            onProgress(Math.round(overall * 100), Math.round((performance.now() - start) / 1000));
          }
          await waitForFrame(signal);
        }
        // Release decoded image memory as soon as this scene and its transition are complete.
        if (bitmap?.close) bitmap.close();
        if (previousBitmap?.close) previousBitmap.close();
      }
      if (recorder.state !== 'inactive') recorder.stop();
      await stopped;
      if (failure) throw failure;
      outputBlob = new Blob(chunks, {type: mimeType});
      if (!outputBlob.size) throw new Error('Видеокодер не вернул файл.');
      onProgress(100, Math.round((performance.now() - start) / 1000));
      return outputBlob;
    } catch (error) {
      if (recorderStarted && recorder.state !== 'inactive') { try { recorder.stop(); } catch (_) {} }
      if (recorderStarted) { try { await stopped; } catch (_) {} }
      throw error;
    } finally {
      // Drop references to recorded chunks on success, cancellation, and failure.
      chunks.length = 0;
      bitmaps.forEach(bitmap => { if (bitmap.close) bitmap.close(); });
      audioSources.forEach(({source})=>{try{source.stop()}catch(_){}});
      stream.getTracks().forEach(track => track.stop());
      if (audioContext) await audioContext.close().catch(() => {});
    }
  }
  window.VirdaMediaExport = {render, width: WIDTH, height: HEIGHT, maxSeconds: MAX_TOTAL_SECONDS};
})();
