let projects=[],currentProject=null;
const $=id=>document.getElementById(id);
let offlineMode=true; // Safe default; user may opt into the same-device FastAPI/ComfyUI runtime.
async function api(url,opts={}){
  if(offlineMode) { const result=await VirdaOffline.route(url,opts); if(opts.signal?.aborted) throw new Error("Экспорт отменён."); return result; }
  let r; try { r=await fetch(url,{headers:{"Content-Type":"application/json"},...opts}); } catch(e) { if(opts.signal?.aborted) throw new Error("Экспорт отменён."); offlineMode=true; await VirdaOffline.setMode("offline"); if($("workMode")) $("workMode").value="offline"; if($("modeDescription")) $("modeDescription").textContent="Локальный сервер недоступен. Переключено на безопасное хранение в браузере."; await VirdaOffline.seed(); toast("Локальный сервер недоступен: включён офлайн-режим"); return VirdaOffline.route(url,opts); }
  const d=await r.json();if(!r.ok)throw new Error(d.detail||"Ошибка запроса");return d;
}
function toast(t){$("toast").textContent=t;$("toast").classList.add("show");setTimeout(()=>$("toast").classList.remove("show"),2800)}
function tab(n){document.querySelectorAll(".tab").forEach(x=>x.classList.toggle("active",x.id===n));document.querySelectorAll(".nav").forEach(x=>x.classList.toggle("active",x.dataset.tab===n));$("pageTitle").textContent={studio:"Студия создания видео",projects:"Мои проекты",settings:"Настройки",director:"Режиссёр ИИ"}[n]}
document.querySelectorAll(".nav").forEach(b=>b.onclick=()=>{tab(b.dataset.tab);if(b.dataset.tab==="projects")renderProjects()});
async function loadProjects(){projects=await api("/api/projects");if(!currentProject||!projects.some(p=>p.id===currentProject.id))currentProject=projects[0];await renderStudio()}
let cachedTimelineShots=[];
function renderTimeline(shots){
  cachedTimelineShots=shots;
  const total=shots.reduce((sum,shot)=>sum+Math.max(1,Math.min(60,Number(shot.duration)||5)),0);
  $("timelineDuration").textContent=total+" сек";
  const video=$("videoTrack"), subtitles=$("subtitleTrack"), audio=$("audioTrack"), voice=$("voiceTrack");
  video.innerHTML=""; subtitles.innerHTML="";
  shots.forEach((shot,index)=>{
    const seconds=Math.max(1,Math.min(60,Number(shot.duration)||5));
    const width=Math.max(9,seconds/Math.max(total,1)*100);
    const clip=document.createElement("button");clip.type="button";clip.draggable=true;clip.className="timeline-clip";clip.style.flexBasis=width+"%";clip.title=shot.title+" · "+seconds+" сек";clip.innerHTML='<b></b><small></small>';clip.querySelector("b").textContent=String(index+1).padStart(2,"0")+" · "+shot.title;clip.querySelector("small").textContent=seconds+" сек";clip.onclick=()=>openShot(shot);clip.ondragstart=event=>{event.dataTransfer.setData("text/plain",shot.id);event.dataTransfer.effectAllowed="move"};clip.ondragover=event=>{event.preventDefault();clip.classList.add("timeline-drop-target")};clip.ondragleave=()=>clip.classList.remove("timeline-drop-target");clip.ondrop=async event=>{event.preventDefault();clip.classList.remove("timeline-drop-target");const dragged=event.dataTransfer.getData("text/plain");if(dragged&&dragged!==shot.id)await moveShot(dragged,shot.id)};video.append(clip);
    const caption=document.createElement("button");caption.type="button";caption.className="timeline-clip subtitle-clip";caption.style.flexBasis=width+"%";caption.title=shot.subtitle||"Субтитр не задан";caption.textContent=shot.subtitle||"—";caption.onclick=()=>openShot(shot);caption.draggable=true;caption.ondragstart=event=>{event.dataTransfer.setData("text/plain",shot.id);event.dataTransfer.effectAllowed="move"};caption.ondragover=event=>event.preventDefault();caption.ondrop=async event=>{event.preventDefault();const dragged=event.dataTransfer.getData("text/plain");if(dragged&&dragged!==shot.id)await moveShot(dragged,shot.id)};subtitles.append(caption);
  });
  const describe=(element,file,kind,startId,volumeId,icon,empty)=>{
    element.innerHTML="";const start=Math.max(0,Math.min(total,Number($(startId)?.value)||0));const volume=Math.max(0,Math.min(100,Number($(volumeId)?.value)||0));
    const clip=document.createElement("div");clip.className="timeline-audio-clip";clip.textContent=file?`${icon} ${file.name} · старт ${start} сек · громкость ${volume}%`:empty;element.append(clip);
  };
  describe(audio,$("filmSoundtrack")?.files?.[0],"music","musicStart","musicVolume","♫","♫ Музыкальная дорожка · не добавлена");
  describe(voice,$("filmVoiceTrack")?.files?.[0],"voice","voiceStart","voiceVolume","🎙","🎙 Дорожка озвучки · не добавлена");
}
async function moveShot(sourceId,targetId){
  if(!currentProject)return;
  try{
    const shots=await api(`/api/projects/${currentProject.id}/shots`);
    const from=shots.findIndex(s=>s.id===sourceId),to=shots.findIndex(s=>s.id===targetId);
    if(from<0||to<0)return;
    const [moved]=shots.splice(from,1);shots.splice(to,0,moved);
    await api(`/api/projects/${currentProject.id}/shots/order`,{method:"PUT",body:JSON.stringify({shot_ids:shots.map(s=>s.id)})});
    await renderStudio();toast("Порядок сцен сохранён");
  }catch(error){toast("Не удалось переставить сцены: "+error.message)}
}
async function restoreProjectAudio(projectId){
  for(const [inputId,kind] of [["filmSoundtrack","music"],["filmVoiceTrack","voice"]]){
    const input=$(inputId);if(!input)continue;
    const stored=await VirdaOffline.getProjectAudio(projectId,kind);
    const transfer=new DataTransfer();
    if(stored?.blob)transfer.items.add(new File([stored.blob],stored.name||`${kind}-track`,{type:stored.type||stored.blob.type||"audio/webm"}));
    input.files=transfer.files;
  }
}
async function renderStudio(){if(!currentProject){$("projectTitle").textContent="Нет выбранного проекта";$("sceneCount").textContent="0 сцен";renderTimeline([]);$("shots").innerHTML="";$("productionStatus").textContent="Создай проект, чтобы начать работу.";return;}$("projectTitle").textContent=currentProject.title;const shots=await api(`/api/projects/${currentProject.id}/shots`);await restoreProjectAudio(currentProject.id);$("sceneCount").textContent=`${shots.length} сцен`;renderTimeline(shots);const wrap=$("shots");wrap.innerHTML="";shots.forEach((s,i)=>{const el=document.createElement("article");el.className="shot";el.innerHTML=`<div class="shot-top"><span class="shot-num">СЦЕНА ${String(i+1).padStart(2,"0")}</span><span class="pill"></span></div><h3></h3><p></p><div class="shot-actions"><button class="small-btn generate">▶ Генерировать</button><button class="small-btn edit">Настроить</button><button class="small-btn delete">Удалить</button></div><div class="message"></div>`;el.querySelector(".pill").textContent=`${s.duration} сек · ${s.aspect_ratio}`;el.querySelector("h3").textContent=s.title;el.querySelector("p").textContent=s.prompt;if(s.image_name){const imageTag=document.createElement("div");imageTag.className="image-indicator";imageTag.textContent="✓ Ключевой кадр: "+s.image_name;el.append(imageTag)}el.querySelector(".generate").onclick=()=>generateShot(s,el);el.querySelector(".edit").onclick=()=>openShot(s);el.querySelector(".delete").onclick=async()=>{if(confirm("Удалить сцену?")){await api(`/api/shots/${s.id}`,{method:"DELETE"});renderStudio()}};wrap.append(el)});await refreshProduction()}
let activeRun=null,productionTimer=null;
function renderProductionOutputs(run){
  const host=$("productionOutputs");if(!host)return;host.innerHTML="";
  const results=[];
  for(const task of (run?.tasks||[])){
    let outputs=task.outputs||[];
    if(typeof outputs==="string"){try{outputs=JSON.parse(outputs)}catch{outputs=[]}}
    if(!Array.isArray(outputs))continue;
    outputs.forEach((file,index)=>{if(file&&typeof file.filename==="string")results.push({task,file,index})});
  }
  if(!results.length){host.textContent="Готовые файлы ComfyUI появятся здесь после завершения генерации.";return}
  const heading=document.createElement("h3");heading.textContent="Результаты генерации";host.append(heading);
  results.forEach(({task,file,index})=>{
    const url=`/api/production/${encodeURIComponent(run.id)}/outputs/${encodeURIComponent(task.id)}/${index}`;
    const card=document.createElement("article");card.className="production-output";
    const title=document.createElement("p");title.textContent=task.title||file.filename;card.append(title);
    const ext=file.filename.split(".").pop().toLowerCase();
    if(["mp4","webm","mov","mkv"].includes(ext)){
      const video=document.createElement("video");video.controls=true;video.preload="metadata";video.src=url;card.append(video);
    }else if(["png","jpg","jpeg","webp","gif"].includes(ext)){
      const image=document.createElement("img");image.loading="lazy";image.alt=task.title||file.filename;image.src=url;card.append(image);
    }
    const link=document.createElement("a");link.href=url;link.textContent="Открыть / сохранить файл";link.target="_blank";link.rel="noopener";card.append(link);
    host.append(card);
  });
}
async function refreshProduction(){if(!currentProject)return;try{const run=await api(`/api/projects/${currentProject.id}/production/latest`);if(!run){$("productionStatus").textContent="Автономный режим готов к запуску.";return}activeRun=run.id;renderProductionOutputs(run);const done=run.tasks.filter(t=>t.status==="completed").length;const failed=run.tasks.filter(t=>t.status==="failed").length;$("productionStatus").textContent=run.status==="waiting_engine"?`План сохранён локально · ${run.tasks.length} сцен ожидают установки видеодвижка.`:`Производство: ${run.status} · ${done}/${run.tasks.length} сцен готово · ${run.progress}%${failed?` · Ошибок: ${failed}`:""}`;if(["queued","running"].includes(run.status))startProductionPolling()}catch(e){$("productionStatus").textContent=e.message}}
function startProductionPolling(){if(productionTimer)clearInterval(productionTimer);productionTimer=setInterval(async()=>{if(!activeRun)return;try{const run=await api(`/api/production/${activeRun}`);renderProductionOutputs(run);const done=run.tasks.filter(t=>t.status==="completed").length;const failed=run.tasks.filter(t=>t.status==="failed").length;$("productionStatus").textContent=`Производство: ${run.status} · ${done}/${run.tasks.length} сцен готово · ${run.progress}%${failed?` · Ошибок: ${failed}`:""}`;if(!["queued","running"].includes(run.status)){clearInterval(productionTimer);productionTimer=null}}catch(e){$("productionStatus").textContent=e.message}},6000)}
$("startProduction").onclick=async()=>{if(!currentProject)return;const b=$("startProduction");b.disabled=true;try{const run=await api(`/api/projects/${currentProject.id}/production/start`,{method:"POST"});activeRun=run.id;await refreshProduction();startProductionPolling();toast("План производства сохранён. Генерация начнётся только после настройки видеодвижка; офлайн-сборка доступна отдельно.")}catch(e){$("productionStatus").textContent=e.message}finally{b.disabled=false}};
let editing=null;
let removeImageRequested=false;
function openShot(s=null){editing=s;removeImageRequested=false;$("modalTitle").textContent=s?"Настроить сцену":"Добавить сцену";$("shotTitle").value=s?.title||"";$("shotPrompt").value=s?.prompt||"";$("shotSubtitle").value=s?.subtitle||"";$("shotDuration").value=s?.duration||5;$("shotTransition").value=s?.transition||"cut";$("shotRatio").value=s?.aspect_ratio||"16:9";$("shotImage").value="";$("imageStatus").textContent=s?.image_name?("Сохранён кадр: "+s.image_name):"Кадр не выбран";$("removeShotImage").hidden=!s?.image_name;$("modalMsg").textContent="";$("modal").classList.remove("hidden")}
$("closeModal").onclick=()=>$("modal").classList.add("hidden");$("addShot").onclick=()=>openShot();
$("shotImage").onchange=()=>{const file=$("shotImage").files?.[0];if(file){removeImageRequested=false;$("imageStatus").textContent="Новый кадр: "+file.name;$("removeShotImage").hidden=true}};
$("removeShotImage").onclick=()=>{removeImageRequested=true;$("shotImage").value="";$("imageStatus").textContent="Кадр будет удалён после сохранения";$("removeShotImage").hidden=true};
$("saveShot").onclick=async()=>{try{const d={title:$("shotTitle").value.trim(),prompt:$("shotPrompt").value.trim(),subtitle:$("shotSubtitle").value.trim(),duration:+$("shotDuration").value,transition:$("shotTransition").value,aspect_ratio:$("shotRatio").value};if(!d.title||d.prompt.length<3)throw new Error("Укажи название сцены и описание не короче 3 символов.");const saved=await api(editing?`/api/shots/${editing.id}`:`/api/projects/${currentProject.id}/shots`,{method:editing?"PUT":"POST",body:JSON.stringify(d)});const file=$("shotImage").files?.[0];if(file)await VirdaOffline.saveShotImage(saved.id,file);else if(removeImageRequested)await VirdaOffline.removeShotImage(saved.id);$("modal").classList.add("hidden");await renderStudio();toast("Сцена сохранена")}catch(e){$("modalMsg").textContent=e.message}};
async function generateShot(s,el){if(offlineMode){const msg=el.querySelector(".message");msg.textContent="Сцена сохранена локально. Для генерации нужно установить совместимый локальный AI-видеодвижок; сейчас он не подключён.";return}if(!s.workflow){toast("Добавь API workflow в настройках сцены");openShot(s);return}const msg=el.querySelector(".message");try{msg.textContent="Отправляю в облачный генератор...";const job=await api(`/api/shots/${s.id}/generate`,{method:"POST",body:JSON.stringify({workflow:s.workflow,prompt_node_id:s.prompt_node_id,prompt_input_key:s.prompt_input_key,prompt:s.prompt})});msg.textContent="Задача запущена";let n=0;const timer=setInterval(async()=>{try{const st=await api(`/api/jobs/${job.job_id}`);msg.textContent=`Статус: ${st.status}`+(st.outputs?.length?` · Файлов: ${st.outputs.length}`:"");if(st.status==="completed"||++n>120)clearInterval(timer)}catch(e){clearInterval(timer);msg.textContent=e.message}},5000)}catch(e){msg.textContent=e.message}}
$("newProject").onclick=async()=>{const title=prompt("Название проекта");if(!title)return;try{currentProject=await api("/api/projects",{method:"POST",body:JSON.stringify({title,description:""})});await loadProjects();toast("Проект создан")}catch(e){toast(e.message)}};
async function renderProjects(){
  const list=$("projectList");list.innerHTML="";projects=await api("/api/projects");
  if(!projects.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="Пока нет проектов. Создай первый проект в студии.";list.append(empty);return}
  projects.forEach(p=>{
    const el=document.createElement("div");el.className="project-card";
    el.innerHTML='<div class="eyebrow">VIRDA PROJECT</div><h3></h3><p class="muted">Открыть проект →</p>';
    el.querySelector("h3").textContent=p.title;
    el.onclick=async()=>{currentProject=p;tab("studio");await renderStudio()};
    const remove=document.createElement("button");remove.type="button";remove.className="small-btn";remove.textContent="Удалить проект";
    remove.onclick=async event=>{
      event.stopPropagation();
      if(!confirm(`Удалить проект «${p.title}» вместе со всеми сценами и материалами?`))return;
      remove.disabled=true;
      try{
        await api(`/api/projects/${p.id}`,{method:"DELETE"});
        if(currentProject?.id===p.id)currentProject=null;
        await loadProjects();
        await renderProjects();
        await renderStudio();
        toast("Проект и его материалы удалены");
      }catch(error){remove.disabled=false;toast("Не удалось удалить проект: "+error.message)}
    };
    el.append(remove);list.append(el);
  });
}
async function loadSettings(){
  const mode=await VirdaOffline.getMode();
  offlineMode=mode!=="local_server";
  $("workMode").value=offlineMode?"offline":"local_server";
  $("modeDescription").textContent=offlineMode
    ?"Данные хранятся только в браузере. Сетевые запросы к backend отключены."
    :"Запросы идут к локальному FastAPI на этом устройстве. Для AI-рендера нужен настроенный ComfyUI.";
}
$("saveSettings").onclick=async()=>{
  try {
    const mode=$("workMode").value;
    await VirdaOffline.setMode(mode);
    offlineMode=mode!=="local_server";
    if(!offlineMode){
      try { await api("/api/health"); }
      catch(e){ offlineMode=true; await VirdaOffline.setMode("offline"); $("workMode").value="offline"; throw new Error("Локальный сервер недоступен. Оставил безопасный офлайн-режим."); }
    }
    await loadProjects();
    await loadSettings();
    $("settingsMsg").textContent=offlineMode
      ?"Включён режим IndexedDB. Проекты сохраняются локально."
      :"Локальный сервер доступен. AI-задачи будут отправляться только на настроенный ComfyUI.";
  } catch(e) { $("settingsMsg").textContent=e.message; }
};
(async()=>{try{await VirdaOffline.seed();await loadSettings();await loadProjects()}catch(e){toast(e.message)}})();

if("serviceWorker" in navigator){window.addEventListener("load",()=>navigator.serviceWorker.register("/sw.js").catch(()=>{}));}

// Local Brain: same-device only. This deliberately bypasses IndexedDB routing for model calls,
// but calls only this app's localhost backend, which itself allows only loopback model URLs.
async function brainApi(path, payload) {
  const response = await fetch(path, {method: payload ? "POST" : "GET", headers: {"Content-Type":"application/json"}, body: payload ? JSON.stringify(payload) : undefined});
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "Локальный мозг недоступен");
  return data;
}
async function refreshBrainStatus() {
  const status = $("brainStatus"); if (!status) return;
  try { const s = await brainApi("/api/brain/status"); status.textContent = s.available ? "Локальная модель подключена · облако отключено" : "Модель не запущена · облако отключено"; }
  catch(e) { status.textContent = "Локальный runtime пока не настроен"; }
}
let lastGeneratedPlan = null;
function renderGeneratedPlan(plan) {
  const host = $("brainOutput"); host.innerHTML = "";
  const heading = document.createElement("h3"); heading.textContent = plan.title || "Сценарный план"; host.append(heading);
  const logline = document.createElement("p"); logline.textContent = plan.logline || ""; host.append(logline);
  if (plan.characters?.length) {
    const chTitle = document.createElement("h3"); chTitle.textContent = "Персонажи"; host.append(chTitle);
    plan.characters.forEach(c => { const p=document.createElement("p"); p.textContent=`${c.name}: ${c.description}`; host.append(p); });
  }
  const scenesTitle=document.createElement("h3"); scenesTitle.textContent=`Сцены (${plan.scenes.length})`; host.append(scenesTitle);
  plan.scenes.forEach(scene => {
    const card=document.createElement("article"); card.className="shot";
    const h=document.createElement("h3"); h.textContent=`${scene.number}. ${scene.title}`; card.append(h);
    const fields=[['Событие',scene.purpose],['Изображение',scene.visual_prompt],['Камера',scene.camera],['Звук',scene.sound],['Длительность',`${scene.duration_seconds} сек.`]];
    fields.forEach(([label,value])=>{const p=document.createElement("p");p.textContent=`${label}: ${value}`;card.append(p)});
    host.append(card);
  });
  const save=document.createElement("button"); save.className="primary full"; save.textContent="Сохранить все сцены в текущий проект";
  save.onclick=async()=>{
    if(!currentProject){toast("Сначала создай или выбери проект");return;}
    save.disabled=true; save.textContent="Сохраняю сцены…";
    try {
      for(const scene of plan.scenes){
        const characterBible=(plan.characters||[]).map(c=>`${c.name}: ${c.description}`).join("\n");
        const prompt=[scene.purpose,`Визуальное описание: ${scene.visual_prompt}`,`Камера: ${scene.camera}`,`Звук: ${scene.sound}`,characterBible?`Постоянство персонажей:\n${characterBible}`:""] .filter(Boolean).join("\n\n");
        await api(`/api/projects/${currentProject.id}/shots`,{method:"POST",body:JSON.stringify({title:scene.title,prompt,duration:Math.max(1,Math.min(60,scene.duration_seconds)),aspect_ratio:"16:9",subtitle:scene.dialogue||scene.subtitle||""})});
      }
      await renderStudio(); toast(`В проект добавлено сцен: ${plan.scenes.length}`); save.textContent="Сцены сохранены";
    } catch(e){save.disabled=false;save.textContent="Повторить сохранение";toast(e.message)}
  };
  host.append(save);
}
$("createFilmPlan")?.addEventListener("click", async () => {
  const idea = $("filmIdea").value.trim(); if (idea.length < 5) { $("brainOutput").textContent = "Опиши идею хотя бы несколькими словами."; return; }
  const b = $("createFilmPlan"); b.disabled = true; $("brainOutput").textContent = "Virda Director обращается к локальной модели…";
  try {
    const r = await brainApi("/api/brain/plan", {idea, genre: $("filmGenre").value, duration_minutes: 3, scene_count: Math.max(2,Math.min(20,+$("filmScenes").value||6))});
    if(!r.validated || !r.plan || !Array.isArray(r.plan.scenes)) throw new Error("Сценарий не прошёл проверку структуры");
    lastGeneratedPlan=r.plan; renderGeneratedPlan(r.plan);
  }
  catch(e) { $("brainOutput").textContent = e.message + "\n\nПроверь локальный llama.cpp runtime и повтори запрос. Облачный fallback отключён."; }
  finally { b.disabled = false; }
});
$("saveBrainConfig")?.addEventListener("click", async () => {
  try { const r = await fetch("/api/brain/config", {method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({url:$("brainUrl").value.trim()})}); const d=await r.json(); if(!r.ok) throw new Error(d.detail); $("brainConfigMsg").textContent="Сохранён локальный адрес: "+d.url; await refreshBrainStatus(); }
  catch(e) { $("brainConfigMsg").textContent=e.message; }
});
$("checkBrain")?.addEventListener("click", refreshBrainStatus);
refreshBrainStatus();



let voiceRecorder=null,voiceStream=null,voiceChunks=[];
$("recordVoice")?.addEventListener("click",async()=>{
  const status=$("voiceRecordStatus"), start=$("recordVoice"), stop=$("stopVoice");
  try{
    if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)throw new Error("Запись микрофона не поддерживается этим браузером.");
    voiceStream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
    const mime=["audio/webm;codecs=opus","audio/webm","audio/mp4"].find(type=>MediaRecorder.isTypeSupported(type));
    voiceRecorder=new MediaRecorder(voiceStream,mime?{mimeType:mime}:undefined);
    voiceChunks=[];
    voiceRecorder.ondataavailable=event=>{if(event.data?.size)voiceChunks.push(event.data)};
    voiceRecorder.onerror=event=>{status.textContent="Ошибка записи: "+(event.error?.message||"неизвестная ошибка")};
    voiceRecorder.onstop=()=>{
      const blob=new Blob(voiceChunks,{type:voiceRecorder.mimeType||"audio/webm"});
      if(!blob.size){
        status.textContent="Пустая запись не добавлена. Попробуй записать голос ещё раз.";
        voiceStream?.getTracks().forEach(track=>track.stop());voiceStream=null;
        start.disabled=false;stop.disabled=true;voiceRecorder=null;voiceChunks=[];
        return;
      }
      const extension=blob.type.includes("mp4")?"m4a":"webm";
      const file=new File([blob],`virda-voiceover-${new Date().toISOString().replace(/[:.]/g,"-")}.${extension}`,{type:blob.type});
      const transfer=new DataTransfer();transfer.items.add(file);$("filmVoiceTrack").files=transfer.files;
      $("filmVoiceTrack").dispatchEvent(new Event("change",{bubbles:true}));
      status.textContent=`Запись готова · ${Math.round(blob.size/1024)} КБ · добавлена в дорожку голоса`;
      voiceStream?.getTracks().forEach(track=>track.stop());voiceStream=null;
      start.disabled=false;stop.disabled=true;
    };
    voiceRecorder.start(250);
    start.disabled=true;stop.disabled=false;status.textContent="Идёт запись с микрофона…";
  }catch(error){voiceStream?.getTracks().forEach(track=>track.stop());voiceStream=null;start.disabled=false;stop.disabled=true;status.textContent=error.message||"Не удалось начать запись."}
});
$("stopVoice")?.addEventListener("click",()=>{
  if(voiceRecorder&&voiceRecorder.state!=="inactive")voiceRecorder.stop();
});
$("filmSoundtrack")?.addEventListener("change",async()=>{
  if(!currentProject)return;
  try{const file=$("filmSoundtrack").files?.[0];if(file)await VirdaOffline.saveProjectAudio(currentProject.id,"music",file);else await VirdaOffline.removeProjectAudio(currentProject.id,"music");renderTimeline(cachedTimelineShots)}
  catch(error){toast("Не удалось сохранить музыку: "+error.message)}
});
$("filmVoiceTrack")?.addEventListener("change",async()=>{
  if(!currentProject)return;
  try{const file=$("filmVoiceTrack").files?.[0];if(file)await VirdaOffline.saveProjectAudio(currentProject.id,"voice",file);else await VirdaOffline.removeProjectAudio(currentProject.id,"voice");renderTimeline(cachedTimelineShots)}
  catch(error){toast("Не удалось сохранить озвучку: "+error.message)}
});
["musicVolume","musicStart","voiceVolume","voiceStart"].forEach(id=>$(id)?.addEventListener("input",()=>renderTimeline(cachedTimelineShots)));
let exportController=null;
$("cancelExport")?.addEventListener("click",()=>exportController?.abort());
$("exportFilm")?.addEventListener("click", async () => {
  if (!currentProject) { toast("Сначала выбери проект"); return; }
  const button = $("exportFilm"), cancel = $("cancelExport"), status = $("exportStatus");
  exportController = new AbortController();
  button.disabled = true; cancel.disabled = false;
  status.textContent = "Подготовка кадров… Не закрывай Virda во время экспорта.";
  try {
    const shots = await api(`/api/projects/${currentProject.id}/shots`, {signal:exportController.signal});
    if (exportController.signal.aborted) throw new Error("Экспорт отменён.");
    if (!shots.length) throw new Error("В проекте пока нет сцен.");
    const totalSeconds = shots.reduce((sum, shot) => sum + Math.max(1, Math.min(60, Number(shot.duration) || 5)), 0);
    if (totalSeconds > 180) throw new Error("Один экспорт ограничен 3 минутами. Раздели фильм на несколько частей.");
    const soundtrack = $("filmSoundtrack")?.files?.[0] || null;
    const voiceTrack = $("filmVoiceTrack")?.files?.[0] || null;
    const audioFiles = [soundtrack, voiceTrack].filter(Boolean);
    const maxAudioTrackBytes = 50 * 1024 * 1024;
    const maxTotalAudioBytes = 80 * 1024 * 1024;
    if (audioFiles.some(file => file.size > maxAudioTrackBytes))
      throw new Error("Одна аудиодорожка превышает 50 МБ. Уменьши размер файла.");
    if (audioFiles.reduce((sum, file) => sum + file.size, 0) > maxTotalAudioBytes)
      throw new Error("Общий размер аудиодорожек превышает 80 МБ. Уменьши размер файлов.");
    const exportShots = [];
    let totalImageBytes = 0;
    let preparedImageCount = 0;
    const maxSceneImageBytes = 30 * 1024 * 1024;
    const maxProjectImageBytes = 100 * 1024 * 1024;
    for (let index = 0; index < shots.length; index++) {
      if (exportController.signal.aborted) throw new Error("Экспорт отменён.");
      status.textContent = `Подготовка кадров: ${index + 1}/${shots.length}… Можно отменить экспорт.`;
      const shot = shots[index];
      const imageBlob = await VirdaOffline.getShotImage(shot.id);
      if (exportController.signal.aborted) throw new Error("Экспорт отменён.");
      if (imageBlob) {
        if (imageBlob.size > maxSceneImageBytes) throw new Error(`Изображение сцены «${shot.title}» слишком большое. Максимум — 30 МБ на изображение.`);
        totalImageBytes += imageBlob.size;
        if (totalImageBytes > maxProjectImageBytes) throw new Error("Общий размер изображений превышает 100 МБ. Уменьши изображения или раздели фильм на части.");
      }
      if (imageBlob) preparedImageCount++;
      exportShots.push({...shot, image_blob: imageBlob});
    }
    if (exportController.signal.aborted) throw new Error("Экспорт отменён.");
    if (!preparedImageCount) throw new Error("В проекте нет изображений сцен. Добавь хотя бы один ключевой кадр перед экспортом.");
    const audioSettings = {music:{volume:Number($("musicVolume")?.value ?? 70),startOffset:Number($("musicStart")?.value ?? 0)},voice:{volume:Number($("voiceVolume")?.value ?? 100),startOffset:Number($("voiceStart")?.value ?? 0)}};
    const exportRatio = $("exportRatio")?.value || "16:9";
    const dimensions = exportRatio === "9:16" ? "720×1280" : exportRatio === "1:1" ? "900×900" : "1280×720";
    const blob = await VirdaMediaExport.render(exportShots, (percent, elapsed) => {
      status.textContent = `Рендер: ${percent}% · ${elapsed} сек. · ${dimensions} · WebM`;
    }, {music:soundtrack,voice:voiceTrack}, audioSettings, exportController.signal, exportRatio);
    const url = URL.createObjectURL(blob), link = document.createElement("a");
    const safeTitle = (currentProject.title || "virda-film").replace(/[^\p{L}\p{N}-]+/gu, "-").slice(0, 40);
    link.href = url; link.download = `${safeTitle || "virda-film"}.webm`;
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    status.textContent = `Готово: ${(blob.size / 1024 / 1024).toFixed(1)} МБ. WebM ${soundtrack || voiceTrack ? "с аудиодорожками" : "без аудио"}. Сцены без изображения оформлены как титульные карточки.`;
    toast("Видеоролик собран и сохранён.");
  } catch (error) {
    status.textContent = error.message || "Не удалось собрать видео.";
  } finally { button.disabled = false; cancel.disabled = true; exportController = null; }
});
