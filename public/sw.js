/* 🏆 승률표 — 최소 Service Worker (앱 설치 조건 충족, 데이터는 항상 네트워크 우선) */
self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (e) { e.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', function (e) {
  if (e.request.method !== 'GET') return;
  var url;
  try { url = new URL(e.request.url); } catch (err) { return; }
  if (url.origin !== self.location.origin) return; // 외부 공개 JSON은 브라우저가 직접 처리
  if (url.pathname.indexOf('/data/') !== -1) {
    // 요약 JSON은 항상 최신을 받는다(캐시 우회)
    e.respondWith(fetch(e.request, { cache: 'no-store' }));
    return;
  }
  e.respondWith(fetch(e.request));
});
