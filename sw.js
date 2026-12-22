/* GLOBE ORACLE sw.js — 2回目以降の起動を速くし、電波が無くても前回の画面を開けるようにする。
   ・画面(HTML)と JSON … まず通信。2.5秒待っても来なければ前回保存した分を出し、裏で保存を更新
   ・?v= 付きのスクリプトと画像 … 保存した分をすぐ使う（中身が変わると v が変わる）
   ・他アプリ（株オラクル等）への通信には触らない */
'use strict';
var CACHE = 'globe-v1', WAIT = 2500;
var BASE = new URL('./', self.location).pathname;

self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (e) {
  e.waitUntil(caches.keys().then(function (ks) {
    /* 同じドメインの他アプリの保存は消さない（自分の古い版だけ消す） */
    return Promise.all(ks.filter(function (k) { return /^globe-/.test(k) && k !== CACHE; }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

function bare(url) { var u = new URL(url); return u.origin + (u.pathname === BASE ? BASE + 'index.html' : u.pathname); }
function marked(r) {   /* 保存分だと画面側に分かるように印を付ける */
  var h = new Headers(r.headers); h.set('x-globe-cache', '1');
  return r.blob().then(function (b) { return new Response(b, { status: r.status, statusText: r.statusText, headers: h }); });
}
function put(key, res) { return caches.open(CACHE).then(function (c) { return c.put(key, res); }).catch(function () {}); }

function networkFirst(e) {
  var key = bare(e.request.url);
  var net = fetch(e.request).then(function (r) {
    if (r.ok) e.waitUntil(put(key, r.clone()));
    return r;
  });
  var saved = caches.open(CACHE).then(function (c) { return c.match(key); });
  return new Promise(function (ok, ng) {
    var done = false, t = setTimeout(function () { saved.then(function (s) { if (s && !done) { done = true; ok(marked(s)); } }); }, WAIT);
    function fallback(err, r) { clearTimeout(t); if (done) return; saved.then(function (s) { if (done) return; done = true; if (s) ok(marked(s)); else if (r) ok(r); else ng(err); }); }
    net.then(function (r) { if (!r.ok) return fallback(null, r); clearTimeout(t); if (!done) { done = true; ok(r); } }, function (err) { fallback(err); });
  });
}
function cacheFirst(e) {
  return caches.open(CACHE).then(function (c) {
    return c.match(e.request).then(function (hit) {
      if (hit) return hit;
      return fetch(e.request).then(function (r) {
        if (r.ok) {
          var copy = r.clone(), me = bare(e.request.url);
          e.waitUntil(c.keys().then(function (ks) {   /* 同じファイルの古い版を消してから保存 */
            return Promise.all(ks.filter(function (k) { return bare(k.url) === me; }).map(function (k) { return c.delete(k); }));
          }).then(function () { return c.put(e.request, copy); }).catch(function () {}));
        }
        return r;
      });
    });
  });
}
self.addEventListener('fetch', function (e) {
  var u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== self.location.origin || u.pathname.indexOf(BASE) !== 0) return;
  if (/\.(js|png)$/.test(u.pathname) && u.searchParams.has('v')) return e.respondWith(cacheFirst(e));
  if (e.request.mode === 'navigate' || /\.(html|json|js|png)$/.test(u.pathname)) e.respondWith(networkFirst(e));
});
