/* Offline-first persistence for Virda Video AI. No network required after app shell is cached. */
const VirdaOffline = (() => {
  const DB_NAME = 'virda-video-local';
  const DB_VERSION = 1;
  let dbPromise;
  function open() {
    if (!('indexedDB' in window)) return Promise.reject(new Error('IndexedDB недоступен'));
    if (!dbPromise) dbPromise = new Promise((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        for (const name of ['projects','shots','runs','jobs','settings']) {
          if (!db.objectStoreNames.contains(name)) db.createObjectStore(name, { keyPath: 'id' });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
    return dbPromise;
  }
  async function all(store) {
    const db = await open();
    return new Promise((resolve,reject) => { const tx=db.transaction(store,'readonly'); const r=tx.objectStore(store).getAll(); r.onsuccess=()=>resolve(r.result); r.onerror=()=>reject(r.error); });
  }
  async function get(store,id) {
    const db=await open(); return new Promise((resolve,reject)=>{const r=db.transaction(store,'readonly').objectStore(store).get(id);r.onsuccess=()=>resolve(r.result||null);r.onerror=()=>reject(r.error);});
  }
  async function put(store,value) {
    const db=await open(); return new Promise((resolve,reject)=>{const tx=db.transaction(store,'readwrite');tx.objectStore(store).put(value);tx.oncomplete=()=>resolve(value);tx.onerror=()=>reject(tx.error);});
  }
  async function del(store,id) {
    const db=await open(); return new Promise((resolve,reject)=>{const tx=db.transaction(store,'readwrite');tx.objectStore(store).delete(id);tx.oncomplete=()=>resolve(true);tx.onerror=()=>reject(tx.error);});
  }
  const id=()=>crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  async function seed(){if((await all('projects')).length)return;const pid=id(),now=Date.now()/1000;await put('projects',{id:pid,title:'Мой первый фильм',description:'Локальный проект Virda',created_at:now});await put('shots',{id:id(),project_id:pid,title:'Первая сцена',prompt:'Кинематографичный общий план горного озера на рассвете, мягкий туман, плавная камера',duration:5,aspect_ratio:'16:9',created_at:now});}
  async function route(url,opts={}) {
    const method=(opts.method||'GET').toUpperCase(), body=opts.body?JSON.parse(opts.body):{};
    let m;
    if(url==='/api/health') return {status:'ok',service:'Virda Video AI Offline',mode:'offline',local_storage:'IndexedDB',video_engine:'not_installed'};
    if(url==='/api/projects' && method==='GET') return (await all('projects')).sort((a,b)=>b.created_at-a.created_at);
    if(url==='/api/projects' && method==='POST'){const p={id:id(),title:body.title,description:body.description||'',created_at:Date.now()/1000};return put('projects',p);}
    if((m=url.match(/^\/api\/projects\/([^/]+)\/shots$/))){const pid=m[1];if(method==='GET')return (await all('shots')).filter(s=>s.project_id===pid).sort((a,b)=>a.created_at-b.created_at);if(method==='POST'){const s={...body,id:id(),project_id:pid,created_at:Date.now()/1000};return put('shots',s);}}
    if((m=url.match(/^\/api\/shots\/([^/]+)$/))){const sid=m[1];if(method==='GET')return get('shots',sid);if(method==='PUT'){const old=await get('shots',sid);if(!old)throw new Error('Сцена не найдена');return put('shots',{...old,...body,id:sid});}if(method==='DELETE'){await del('shots',sid);return {deleted:true};}}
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
  return {route,seed};
})();
