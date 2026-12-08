// Service worker del portal del socio (S10-D45, US-194). Solo maneja `push` y `notificationclick`:
// sin `fetch`, sin caché, sin modo sin conexión y sin llamadas al servidor. El texto del aviso viene genérico
// en el payload (sin datos personales; se ve en la pantalla bloqueada, L-3). Sin dependencias.
"use strict";

// El icono es cuadrado (192 px, la marca sobre --black); la insignia de Android es la marca sola, que se pinta como silueta.
const ICON = "/brand/apex-icon-192.png";
const BADGE = "/brand/apex-badge-96.png";
const HOME = "/mi";
const TAG = "apex-aviso";
const DEFAULT_TITLE = "APEX";
const DEFAULT_BODY = "Tienes un aviso nuevo en APEX.";
const MAX_TITLE = 80;
const MAX_BODY = 240;
// Solo rutas propias del portal: /mi, /mi/..., con consulta opcional. Sin `//`, `\`, esquema ni `..`.
const OWN_ROUTE = /^\/mi(\/[A-Za-z0-9._~\-/]*)?(\?[A-Za-z0-9._~\-=&%]*)?$/;

function safeUrl(value) {
  if (typeof value !== "string" || !OWN_ROUTE.test(value)) return HOME;
  if (value.indexOf("//") !== -1 || value.indexOf("..") !== -1) return HOME;
  return value;
}

// Una ventana del propio origen cuya ruta es /mi o cuelga de /mi/.
function isPortalWindow(value) {
  try {
    const parsed = new URL(value);
    return parsed.origin === self.location.origin && (parsed.pathname === HOME || parsed.pathname.indexOf(HOME + "/") === 0);
  } catch {
    return false;
  }
}

function text(value, fallback, max) {
  if (typeof value !== "string") return fallback;
  const clean = value.trim();
  return clean === "" ? fallback : clean.slice(0, max);
}

function readPayload(event) {
  if (!event.data) return {};
  try {
    const parsed = event.data.json();
    return parsed !== null && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

self.addEventListener("push", function (event) {
  const payload = readPayload(event);
  event.waitUntil(
    self.registration.showNotification(text(payload.title, DEFAULT_TITLE, MAX_TITLE), {
      body: text(payload.body, DEFAULT_BODY, MAX_BODY),
      icon: ICON,
      badge: BADGE,
      data: { url: safeUrl(payload.url) },
      // Un aviso nuevo reemplaza al anterior en vez de apilarse, y vuelve a sonar.
      tag: TAG,
      renotify: true,
    }),
  );
});

self.addEventListener("notificationclick", function (event) {
  event.notification.close();
  const data = event.notification.data;
  const url = safeUrl(data && data.url);
  const absolute = self.location.origin + url;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (windows) {
      for (const client of windows) {
        if (client.url === absolute) return client.focus();
      }
      for (const client of windows) {
        if (!isPortalWindow(client.url)) continue;
        // Otra pantalla del portal ya abierta: se lleva al aviso en vez de abrir una ventana más.
        return client.navigate(url).then(
          function () {
            return client.focus();
          },
          function () {
            return self.clients.openWindow(url);
          },
        );
      }
      return self.clients.openWindow(url);
    }),
  );
});
