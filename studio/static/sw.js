// SaisPress Studio service worker: makes the app installable on phones and shows a
// "restarting" page when the server is between two runs (about 2 minutes every 5 h 30).
const CACHE = "studio-v2";
const SHELL = ["/offline", "/static/icon-192.png", "/static/icon.svg"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

// Network only (jobs, logins and files must be fresh). Page loads that fail get the offline page.
self.addEventListener("fetch", (e) => {
  if (e.request.mode !== "navigate") return;
  e.respondWith(
    fetch(e.request).then((r) => (r.status >= 502 && r.status <= 504 ? caches.match("/offline").then((o) => o || r) : r))
      .catch(() => caches.match("/offline"))
  );
});

// Push from Studio: new event (Events tab) or strong story for the presenter (Info tab).
self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch { d = { body: e.data && e.data.text() }; }
  e.waitUntil(self.registration.showNotification(d.title || "SaisPress Studio", {
    body: d.body || "", icon: "/static/icon-192.png", badge: "/static/icon-192.png",
    tag: d.tag || undefined, data: { url: d.url || "/?tab=events" },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || "/?tab=events";
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    for (const c of list) if ("focus" in c) { c.postMessage({ tab: new URL(url, self.location.origin).searchParams.get("tab") || "events" }); return c.focus(); }
    return self.clients.openWindow(url);
  }));
});
