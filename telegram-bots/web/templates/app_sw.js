// Service worker: tətbiqin qabığı (səhifə, stil, skript, ikon) keşlənir — tez açılır.
// Yükləmə API-si və fayllar heç vaxt keşlənmir.
const CACHE = "app-shell-v1";
const SHELL = ["/app/", "/static/app/app.css", "/static/app/app.js", "/static/app/icon-192.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/app/api/") || url.pathname.startsWith("/app/files/")) return;
  // Əvvəlcə şəbəkə (yeni versiya), olmasa keş
  e.respondWith(fetch(e.request).then(resp => {
    if (resp.ok && SHELL.includes(url.pathname)) {
      const copy = resp.clone();
      caches.open(CACHE).then(c => c.put(url.pathname, copy));
    }
    return resp;
  }).catch(() => caches.match(url.pathname)));
});
