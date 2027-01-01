// 网页存在本机：打开先用本机的，断网也能用。收到版本号才下载新版，下载完整才替换旧版。
const C='x8l-bench', PAGE=new URL('./',self.registration.scope).href;
const get=async v=>{const r=await fetch(PAGE+'index.html?v='+encodeURIComponent(v),{cache:'reload'});const t=await r.text();
  if(!r.ok||(v!=='install'&&!t.includes("const VER='"+v+"'"))||!t.trimEnd().endsWith('</html>'))throw 0;
  await(await caches.open(C)).put(PAGE,new Response(t,{headers:{'Content-Type':'text/html; charset=utf-8'}}))};
self.addEventListener('install',e=>e.waitUntil(get('install').then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{if(e.request.mode==='navigate')e.respondWith(caches.match(PAGE).then(r=>r||fetch(e.request)))});
self.addEventListener('message',e=>e.waitUntil(get(e.data).then(()=>e.ports[0].postMessage(true),()=>e.ports[0].postMessage(false))));
