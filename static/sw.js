const CACHE='taskflore-shell-v17-office';
const SHELL=['/','/styles.css?v=office-redesign-20261217','/theme.css?v=office-redesign-20261217','/app.js?v=office-redesign-20261217','/preview.js?v=office-redesign-20261217','/avatar3d.js?v=office-redesign-20261217','/assets/taskflore-ai-manager.webp.b64','/manifest.json','/icon.svg'];
self.addEventListener('install',event=>event.waitUntil(caches.open(CACHE).then(cache=>cache.addAll(SHELL)).then(()=>self.skipWaiting())));
self.addEventListener('activate',event=>event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(key=>key!==CACHE).map(key=>caches.delete(key)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',event=>{if(event.request.method!=='GET'||new URL(event.request.url).pathname.startsWith('/api/'))return;event.respondWith(fetch(event.request).then(response=>{const copy=response.clone();caches.open(CACHE).then(cache=>cache.put(event.request,copy));return response}).catch(()=>caches.match(event.request)))});
