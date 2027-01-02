/* Service Worker Web Push — Cold Chain Monitoring (servi à /sw.js) */

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

function isSafeTargetUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return null;
  try {
    const resolved = new URL(rawUrl, self.location.origin);
    if (resolved.origin === self.location.origin) {
      return resolved.href;
    }
  } catch (e) {
    return null;
  }
  return null;
}

self.addEventListener("push", (event) => {
  let payload = {};
  if (event.data) {
    try {
      payload = event.data.json();
    } catch (e) {
      payload = { body: event.data.text() };
    }
  }

  const title = payload.title || "Alerte Chaîne du Froid";
  const body = payload.body || "Un incident nécessite votre attention.";
  const url = payload.url || "/";
  const ackUrl = payload.ack_url || url;

  const actions = [];
  if (ackUrl) {
    actions.push({ action: "ack", title: "Accuser réception" });
  }
  actions.push({ action: "open", title: "Voir l'alerte" });

  const options = {
    body,
    tag: payload.tag || undefined,
    requireInteraction: true,
    data: {
      url,
      ack_url: ackUrl,
    },
    actions,
  };

  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const data = event.notification.data || {};
  const requestedUrl = event.action === "ack" ? (data.ack_url || data.url) : data.url;
  const targetUrl = isSafeTargetUrl(requestedUrl) || new URL("/", self.location.origin).href;

  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if (client.url === targetUrl && "focus" in client) {
          return client.focus();
        }
      }
      for (const client of clientList) {
        if ("navigate" in client && "focus" in client && client.url.startsWith(self.location.origin)) {
          return client.navigate(targetUrl).then(() => client.focus());
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
      return undefined;
    })
  );
});
