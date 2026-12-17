/* AI Manager PWA Service Worker: Web Push + deep-link navigation */
self.addEventListener("install", (event) => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("push", (event) => {
  let data = {
    title: "NEX11 AI Manager",
    body: "有新的計畫狀態更新",
    url: "/ai/",
    tag: "ai-manager",
  };
  try {
    if (event.data) {
      Object.assign(data, event.data.json());
    }
  } catch (err) {
    if (event.data) {
      data.body = event.data.text();
    }
  }
  event.waitUntil(
    self.registration.showNotification(data.title, {
      body: data.body,
      tag: data.tag || "ai-manager",
      icon: "/ai/assets/icon-192.png",
      badge: "/ai/assets/icon-192.png",
      data: { url: data.url || "/ai/" },
      renotify: true,
    })
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const targetUrl = (event.notification.data && event.notification.data.url) || "/ai/";
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
      for (const client of clients) {
        if (client.url.includes("/ai/")) {
          client.focus();
          client.postMessage({ type: "navigate", url: targetUrl });
          return;
        }
      }
      return self.clients.openWindow(targetUrl);
    })
  );
});
