// Neueste Version aus dem Netz, ohne Netz aus dem Zwischenspeicher
self.addEventListener('fetch',e=>{if(e.request.method!=='GET'||!e.request.url.startsWith('http'))return;
 e.respondWith(caches.open('drumscore').then(c=>fetch(e.request).then(r=>{c.put(e.request,r.clone());return r}).catch(()=>c.match(e.request))))});
self.addEventListener('install',e=>e.waitUntil(caches.open('drumscore').then(c=>c.addAll(['./','manifest.json','icon.png']))));
