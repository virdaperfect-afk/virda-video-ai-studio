/* Offline-first persistence for Virda Video AI. No network required after app shell is cached. */
const VirdaOffline = (() => {
  const DB_NAME = 'virda-video-local';
  const DB_VERSION = 3;
  let dbPromise;
  function open() {
    if (!('indexedDB' in window)) return Promise.reject(new Error('IndexedDB недоступен'));
    if (!dbPromise) dbPromise = new Promise((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        for (const name of ['projects','shots','runs','jobs','settings','shot_images','project_media']) {
          if (!db.objectStoreNames.contains(name)) db.createObjectStore(name, { keyPath: 'id' });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
    return dbPromise;
  }
  function watchTransaction(tx, reject) {
    const fail = () => reject(tx.error || new Error('Операция локального хранилища прервана'));
    tx.onerror = fail;
    tx.onabort = fail;
  }
  async function all(store) {
    const db = await open();
    return new Promise((resolve,reject) => {
      const tx=db.transaction(store,'readonly'); watchTransaction(tx,reject);
      const r=tx.objectStore(store).getAll(); r.onsuccess=()=>resolve(r.result); r.onerror=()=>reject(r.error);
    });
  }
  async function get(store,id) {
    const db=await open();
    return new Promise((resolve,reject)=>{
      const tx=db.transaction(store,'readonly'); watchTransaction(tx,reject);
      const r=tx.objectStore(store).get(id);r.onsuccess=()=>resolve(r.result||null);r.onerror=()=>reject(r.error);
    });
  }
  async function put(store,value) {
    const db=await open();
    return new Promise((resolve,reject)=>{
      const tx=db.transaction(store,'readwrite'); watchTransaction(tx,reject);
      tx.objectStore(store).put(value);tx.oncomplete=()=>resolve(value);
    });
  }
  async function del(store,id) {
    const db=await open();
    return new Promise((resolve,reject)=>{
      const tx=db.transaction(store,'readwrite'); watchTransaction(tx,reject);
      tx.objectStore(store).delete(id);tx.oncomplete=()=>resolve(true);
    });
  }
  async function saveShotImage(shotId, file) {
    if (!file || !(file instanceof Blob)) throw new Error('Выбери файл изображения.');
    if (file.size > 12 * 1024 * 1024) throw new Error('Изображение должно быть не больше 12 МБ.');
    const bytes = new Uint8Array(await file.slice(0, 12).arrayBuffer());
    const jpeg = bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255;
    const png = bytes[0] === 137 && bytes[1] === 80 && bytes[2] === 78 && bytes[3] === 71;
    const webp = bytes[0] === 82 && bytes[1] === 73 && bytes[2] === 70 && bytes[3] === 70 &&
                 bytes[8] === 87 && bytes[9] === 69 && bytes[10] === 66 && bytes[11] === 80;
    if (!jpeg && !png && !webp) throw new Error('Поддерживаются только JPEG, PNG и WebP.');
    const type = jpeg ? 'image/jpeg' : png ? 'image/png' : 'image/webp';
    const name = (file.name || 'keyframe').slice(0, 120);
    const db = await open();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(['shot_images', 'shots'], 'readwrite');
      watchTransaction(tx, reject);
      const shots = tx.objectStore('shots');
      const request = shots.get(shotId);
      request.onsuccess = () => {
        const shot = request.result;
        if (!shot) { tx.abort(); reject(new Error('Сцена не найдена.')); return; }
        tx.objectStore('shot_images').put({id: shotId, blob: file, type, name, size: file.size});
        shots.put({...shot, image_name: name, image_type: type, image_size: file.size});
      };
      request.onerror = () => reject(request.error);
      tx.oncomplete = resolve;
    });
    return true;
  }
  async function getShotImage(shotId) {
    const row = await get('shot_images', shotId);
    return row ? row.blob : null;
  }
  async function removeShotImage(shotId) {
    const db = await open();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(['shot_images', 'shots'], 'readwrite');
      watchTransaction(tx, reject);
      tx.objectStore('shot_images').delete(shotId);
      const request = tx.objectStore('shots').get(shotId);
      request.onsuccess = () => {
        const shot = request.result;
        if (shot) {
          delete shot.image_name; delete shot.image_type; delete shot.image_size;
          tx.objectStore('shots').put(shot);
        }
      };
      request.onerror = () => reject(request.error);
      tx.oncomplete = resolve;
    });
    return true;
  }
  async function saveProjectAudio(projectId, kind, file) {
    if (!['music', 'voice'].includes(kind)) throw new Error('Неизвестный тип аудиодорожки.');
    if (!file || !(file instanceof Blob) || !file.type.startsWith('audio/')) throw new Error('Выбери корректный аудиофайл.');
    if (file.size > 50 * 1024 * 1024) throw new Error('Одна аудиодорожка не может превышать 50 МБ.');
    const db = await open();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(['projects', 'project_media'], 'readwrite');
      watchTransaction(tx, reject);
      const request = tx.objectStore('projects').get(projectId);
      request.onsuccess = () => {
        if (!request.result) { tx.abort(); reject(new Error('Проект не найден')); return; }
        tx.objectStore('project_media').put({
          id: `${projectId}:${kind}`, project_id: projectId, kind,
          name: (file.name || `${kind}-track`).slice(0, 160),
          type: file.type, size: file.size, blob: file
        });
      };
      request.onerror = () => reject(request.error);
      tx.oncomplete = resolve;
    });
    return true;
  }
  async function getProjectAudio(projectId, kind) {
    return get('project_media', `${projectId}:${kind}`);
  }
  async function removeProjectAudio(projectId, kind) {
    if (!['music', 'voice'].includes(kind)) throw new Error('Неизвестный тип аудиодорожки.');
    return del('project_media', `${projectId}:${kind}`);
  }
  async function deleteProject(projectId) {
    const db = await open();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(['projects', 'shots', 'shot_images', 'runs', 'jobs', 'project_media'], 'readwrite');
      watchTransaction(tx, reject);
      const projects = tx.objectStore('projects');
      const shots = tx.objectStore('shots');
      const images = tx.objectStore('shot_images');
      const runs = tx.objectStore('runs');
      const jobs = tx.objectStore('jobs');
      const media = tx.objectStore('project_media');
      const requests = {
        project: projects.get(projectId),
        shots: shots.getAll(),
        runs: runs.getAll(),
        jobs: jobs.getAll(),
        media: media.getAll()
      };
      const results = {};
      let pending = Object.keys(requests).length;
      const ready = () => {
        if (--pending !== 0) return;
        if (!results.project) { tx.abort(); reject(new Error('Проект не найден')); return; }
        const shotIds = new Set(results.shots.filter(shot => shot.project_id === projectId).map(shot => shot.id));
        results.shots.filter(shot => shot.project_id === projectId).forEach(shot => shots.delete(shot.id));
        shotIds.forEach(id => images.delete(id));
        results.runs.filter(run => run.project_id === projectId).forEach(run => runs.delete(run.id));
        results.jobs.filter(job => shotIds.has(job.shot_id)).forEach(job => jobs.delete(job.id));
        results.media.filter(item => item.project_id === projectId).forEach(item => media.delete(item.id));
        projects.delete(projectId);
      };
      Object.entries(requests).forEach(([key, request]) => {
        request.onsuccess = () => { results[key] = request.result; ready(); };
        request.onerror = () => reject(request.error);
      });
      tx.oncomplete = resolve;
    });
    return true;
  }
  async function reorderShots(projectId, shotIds) {
    const db = await open();
    await new Promise((resolve, reject) => {
      const tx = db.transaction('shots', 'readwrite');
      watchTransaction(tx, reject);
      const store = tx.objectStore('shots');
      const request = store.getAll();
      request.onsuccess = () => {
        const shots = request.result.filter(shot => shot.project_id === projectId);
        if (!Array.isArray(shotIds) || shotIds.length !== shots.length ||
            new Set(shotIds).size !== shots.length ||
            shotIds.some(id => !shots.some(shot => shot.id === id))) {
          tx.abort();
          reject(new Error('Список должен содержать все сцены проекта ровно по одному разу'));
          return;
        }
        const byId = new Map(shots.map(shot => [shot.id, shot]));
        shotIds.forEach((id, position) => store.put({...byId.get(id), position}));
      };
      request.onerror = () => reject(request.error);
      tx.oncomplete = resolve;
    });
    return {saved: true, shot_ids: shotIds};
  }
  async function deleteShot(shotId) {
    const db = await open();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(['shot_images', 'shots'], 'readwrite');
      watchTransaction(tx, reject);
      tx.objectStore('shot_images').delete(shotId);
      tx.objectStore('shots').delete(shotId);
      tx.oncomplete = resolve;
    });
    return true;
  }
  const id=()=>crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  async function seed(){if((await all('projects')).length)return;const pid=id(),now=Date.now()/1000;await put('projects',{id:pid,title:'Мой первый фильм',description:'Локальный проект Virda',created_at:now});await put('shots',{id:id(),project_id:pid,title:'Первая сцена',prompt:'Кинематографичный общий план горного озера на рассвете, мягкий туман, плавная камера',duration:5,aspect_ratio:'16:9',created_at:now});}
  async function route(url,opts={}) {
    const method=(opts.method||'GET').toUpperCase(), body=opts.body?JSON.parse(opts.body):{};
    let m;
    if(url==='/api/health') return {status:'ok',service:'Virda Video AI Offline',mode:'offline',local_storage:'IndexedDB',video_engine:'not_installed'};
    if(url==='/api/projects' && method==='GET') return (await all('projects')).sort((a,b)=>b.created_at-a.created_at);
    if(url==='/api/projects' && method==='POST'){const p={id:id(),title:body.title,description:body.description||'',created_at:Date.now()/1000};return put('projects',p);}
    if((m=url.match(/^\/api\/projects\/([^/]+)$/)) && method==='DELETE'){await deleteProject(m[1]);return {deleted:true};}
    if((m=url.match(/^\/api\/projects\/([^/]+)\/shots$/))){const pid=m[1];if(method==='GET')return (await all('shots')).filter(s=>s.project_id===pid).sort((a,b)=>(a.position??0)-(b.position??0)||a.created_at-b.created_at);if(method==='POST'){const existing=(await all('shots')).filter(s=>s.project_id===pid);const s={...body,transition:body.transition||'cut',id:id(),project_id:pid,position:existing.reduce((n,x)=>Math.max(n,x.position??-1),-1)+1,created_at:Date.now()/1000};return put('shots',s);}}
    if((m=url.match(/^\/api\/projects\/([^/]+)\/shots\/order$/)) && method==='PUT')return reorderShots(m[1],body.shot_ids);
    if((m=url.match(/^\/api\/shots\/([^/]+)$/))){const sid=m[1];if(method==='GET')return get('shots',sid);if(method==='PUT'){const old=await get('shots',sid);if(!old)throw new Error('Сцена не найдена');return put('shots',{...old,...body,id:sid});}if(method==='DELETE'){await deleteShot(sid);return {deleted:true};}}
    if((m=url.match(/^\/api\/projects\/([^/]+)\/production\/start$/)) && method==='POST'){
      const pid=m[1],shots=(await all('shots')).filter(s=>s.project_id===pid);if(!shots.length)throw new Error('В проекте пока нет сцен');
      const rid=id(),now=Date.now()/1000,tasks=[];for(const s of shots)tasks.push({id:id(),shot_id:s.id,title:s.title,status:'waiting_engine',attempts:0,outputs:[],error:'Локальный видеодвижок ещё не установлен'});
      const run={id:rid,project_id:pid,status:'waiting_engine',created_at:now,updated_at:now,tasks,progress:0};await put('runs',run);return run;
    }
    if((m=url.match(/^\/api\/projects\/([^/]+)\/production\/latest$/))){const runs=(await all('runs')).filter(r=>r.project_id===m[1]).sort((a,b)=>b.created_at-a.created_at);return runs[0]||null;}
    if((m=url.match(/^\/api\/production\/([^/]+)$/)))return get('runs',m[1]);
    if((m=url.match(/^\/api\/shots\/([^/]+)\/generate$/))){const job={job_id:id(),shot_id:m[1],status:'waiting_engine',outputs:[],message:'Нужен локальный видеодвижок'};await put('jobs',{id:job.job_id,...job});return job;}
    if((m=url.match(/^\/api\/jobs\/([^/]+)$/)))return get('jobs',m[1]);
    if(url==='/api/settings' && method==='GET')return (await get('settings','local'))||{id:'local',mode:'offline'};
    if(url==='/api/settings' && method==='PUT')return put('settings',{id:'local',...body,mode:'offline'});
    throw new Error('Эта операция пока недоступна в локальном режиме');
  }
  async function getMode(){const value=await get('settings','local');return value?.mode==='local_server'?'local_server':'offline';}
  async function setMode(mode){if(!['offline','local_server'].includes(mode))throw new Error('Неизвестный режим работы');return put('settings',{id:'local',mode});}
  return {route,seed,saveShotImage,getShotImage,removeShotImage,saveProjectAudio,getProjectAudio,removeProjectAudio,getMode,setMode};
})();
