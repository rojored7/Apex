// S10-F5 (US-193, US-194; S10-D45) contra el stack de Compose: «Mis avisos» y el push web del portal del socio.
// - El socio activa su cuenta con el enlace, entra y abre «Mis avisos». ANTES del gesto no hay ningún service worker registrado.
// - Concede el permiso de notificaciones por contexto y pulsa «Activar notificaciones»: se registra /sw.js (alcance /mi), se pide la llave pública
//   VAPID y el alta queda guardada en el api (POST /me/push-subscription, 201). La suscripción del navegador se SUSTITUYE por una ficticia: el
//   Chromium de la prueba no puede hablar con FCM. Con el alta viva, el interruptor «Notificación en el celular (push)» deja de estar apagado.
// - Un `push` entregado al service worker por CDP (`ServiceWorker.deliverPushMessage`) muestra la notificación con su título, cuerpo e icono.
// - «Desactivar notificaciones» da de baja en el api (DELETE, 204) y el interruptor de push vuelve a quedar apagado.
// - axe en 390 × 844 sobre /mi/avisos, sin y con push activo.
// Requiere VAPID_PUBLIC_KEY y VAPID_SUBJECT en el .env del api (el push viene apagado en desarrollo): sin ellos el api responde 503 `push_unavailable`
// y la spec se omite. Si el correo del ensayo está configurado, el enlace sale por correo y no se devuelve: también se omite. Sin E2E_BASE_URL se omite.
// Idempotente: correo, documento y suscripción ficticia únicos por corrida; el socio se da de baja al terminar. Nada del endpoint ni de las llaves se imprime.
import { randomBytes } from "node:crypto";
import { expect, test, type BrowserContext, type ConsoleMessage, type Page } from "@playwright/test";
import { axeViolations } from "../helpers/axe";
import { abrirCuentaDePortal, activarYEntrar, crearSocioConCorreo, type SocioDePortal } from "../helpers/portal";
import { darDeBajaSocio, loginComo } from "../helpers/stack";

const ON_STACK = process.env.E2E_BASE_URL !== undefined;
const PORTAL_VIEWPORT = { width: 390, height: 844 } as const;
const PUSH_SWITCH = "Notificación en el celular (push)";
const ICON_PATH = "/brand/apex-icon-192.png";

interface FakePush {
  endpoint: string;
  p256dh: string;
  auth: string;
}

/** Una suscripción ficticia: un anfitrión que el api admite, llaves con la forma real y valores únicos por corrida. */
function suscripcionFicticia(): FakePush {
  return {
    endpoint: `https://fcm.googleapis.com/fcm/send/e2e-${randomBytes(12).toString("hex")}`,
    p256dh: randomBytes(65).toString("base64url"),
    auth: randomBytes(16).toString("base64url"),
  };
}

/** Sustituye `PushManager.subscribe` y `getSubscription` (el navegador de la prueba no llega a FCM). El estado vive en sessionStorage para sobrevivir a una recarga. */
async function sustituirSuscripcion(context: BrowserContext, fake: FakePush): Promise<void> {
  await context.addInitScript((value) => {
    // El Chromium sin cabeza concede el permiso (Permissions API: granted) pero `Notification.permission` sigue diciendo «denied»: se alinea.
    if (typeof Notification !== "undefined") {
      Object.defineProperty(Notification, "permission", { get: () => "granted" });
      Notification.requestPermission = () => Promise.resolve("granted");
    }
    if (typeof PushManager === "undefined") return;
    const STORE = "apex-e2e-push";
    const subscription = {
      endpoint: value.endpoint,
      toJSON: () => ({ endpoint: value.endpoint, keys: { p256dh: value.p256dh, auth: value.auth } }),
      unsubscribe: () => {
        sessionStorage.removeItem(STORE);
        return Promise.resolve(true);
      },
    };
    PushManager.prototype.subscribe = function () {
      sessionStorage.setItem(STORE, "1");
      return Promise.resolve(subscription as unknown as PushSubscription);
    };
    PushManager.prototype.getSubscription = function () {
      return Promise.resolve(sessionStorage.getItem(STORE) === "1" ? (subscription as unknown as PushSubscription) : null);
    };
  }, fake);
}

async function abrirAvisos(member: Page): Promise<void> {
  await member.getByRole("navigation", { name: "Menú del portal" }).getByRole("link", { name: "Yo" }).click();
  await member.getByRole("link", { name: /Mis avisos y notificaciones/ }).click();
  await expect.poll(() => new URL(member.url()).pathname).toBe("/mi/avisos");
  await expect(member.getByRole("heading", { level: 1, name: "Mis avisos" })).toBeVisible();
}

/** El id de registro del service worker del portal, por el evento de CDP. */
async function idDeRegistro(registros: Map<string, string>): Promise<string> {
  await expect.poll(() => [...registros.values()].find((scope) => new URL(scope).pathname === "/mi") ?? "", { timeout: 15_000 }).not.toBe("");
  const found = [...registros.entries()].find(([, scope]) => new URL(scope).pathname === "/mi");
  if (!found) throw new Error("No se vio el registro del service worker del portal.");
  return found[0];
}

test.describe("Portal del socio, avisos y push, contra el stack", () => {
  test.skip(!ON_STACK, "solo contra el stack (E2E_BASE_URL) con D6 y F1; en preview no hay api");

  test("el socio activa el push, recibe una notificación y lo desactiva", async ({ page, browser }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const token = await loginComo(page);
    let socio: SocioDePortal | null = null;
    const contextos: BrowserContext[] = [];
    const fallos: Error[] = [];
    const limpiar = async (accion: () => Promise<void>): Promise<void> => {
      try {
        await accion();
      } catch (error) {
        fallos.push(error instanceof Error ? error : new Error(String(error)));
      }
    };
    try {
      socio = await crearSocioConCorreo(page, token);
      const body = await abrirCuentaDePortal(page, token, socio.id);
      test.skip(body.email_sent || body.activation_url === null, "El enlace salió por correo: la activación con enlace se prueba con el correo sin configurar (la CI no tiene SMTP).");
      const fake = suscripcionFicticia();
      const context = await browser.newContext({ viewport: PORTAL_VIEWPORT });
      contextos.push(context);
      await context.grantPermissions(["notifications"], { origin: new URL(process.env.E2E_BASE_URL ?? "http://localhost").origin });
      await sustituirSuscripcion(context, fake);
      const errores: string[] = [];
      context.on("console", (message: ConsoleMessage) => {
        if (message.type() === "error") errores.push(message.text());
      });
      const member = await activarYEntrar(context, body.activation_url ?? "", socio.email);

      // 1. «Mis avisos»: sin gesto, no hay service worker ni registro.
      await abrirAvisos(member);
      await expect(member.getByTestId("push-state")).toHaveText("No activadas");
      expect(context.serviceWorkers()).toHaveLength(0);
      expect(await member.evaluate(async () => (await navigator.serviceWorker.getRegistrations()).length)).toBe(0);
      await expect(member.getByRole("switch", { name: PUSH_SWITCH })).toBeDisabled();
      await expect(member.getByRole("switch", { name: "Correo" })).toBeVisible();
      expect(await axeViolations(member)).toEqual([]);

      // 2. El gesto: se registra /sw.js, sale la llave pública y el alta queda guardada en el api.
      const cdp = await context.newCDPSession(member);
      const registros = new Map<string, string>();
      cdp.on("ServiceWorker.workerRegistrationUpdated", (event) => {
        for (const registro of event.registrations) registros.set(registro.registrationId, registro.scopeURL);
      });
      await cdp.send("ServiceWorker.enable");
      const alta = member.waitForResponse((response) => new URL(response.url()).pathname === "/api/v1/me/push-subscription" && response.request().method() === "POST");
      alta.catch(() => undefined); // si la spec se omite por el 503, la espera sin dueño no debe quedar rechazada
      const llave = member.waitForResponse((response) => new URL(response.url()).pathname === "/api/v1/me/push-public-key");
      await member.getByRole("button", { name: "Activar notificaciones" }).click();
      const respuestaLlave = await llave;
      test.skip(respuestaLlave.status() === 503, "El push está apagado en este stack (faltan VAPID_PUBLIC_KEY y VAPID_SUBJECT en el .env del api).");
      expect(respuestaLlave.status()).toBe(200);
      const respuestaAlta = await alta;
      expect(respuestaAlta.status()).toBe(201);
      expect(((await respuestaAlta.json()) as { created: boolean }).created).toBe(true);
      await expect(member.getByTestId("push-state")).toHaveText("Activas");
      // El alta viva hace aparecer la fila `push` en GET /me/channels: el interruptor deja de estar deshabilitado.
      await expect(member.getByRole("switch", { name: PUSH_SWITCH })).toBeEnabled();
      // La preferencia nace apagada: el socio la enciende y el api la guarda (PATCH /me/channels).
      await member.getByRole("switch", { name: PUSH_SWITCH }).click();
      await expect(member.getByRole("switch", { name: PUSH_SWITCH })).toHaveAttribute("aria-checked", "true");
      expect(await axeViolations(member)).toEqual([]);

      // 3. Un `push` llega al service worker por CDP y se muestra la notificación.
      await expect
        .poll(() => member.evaluate(async () => (await navigator.serviceWorker.getRegistration("/mi"))?.active?.state ?? "sin-activar"), { timeout: 15_000 })
        .toBe("activated");
      const registrationId = await idDeRegistro(registros);
      const worker = context.serviceWorkers()[0];
      if (!worker) throw new Error("No se vio el service worker del portal.");
      // El Chromium sin cabeza no puede mostrar notificaciones del sistema (showNotification lanza «No notification permission»), así que se
      // registra lo que el service worker PIDE mostrar: el `push` entregado por CDP recorre el manejador real de /sw.js hasta showNotification.
      await worker.evaluate(() => {
        const scope = globalThis as unknown as { registration: ServiceWorkerRegistration; __mostradas: { title: string; options: NotificationOptions }[] };
        scope.__mostradas = [];
        scope.registration.showNotification = (title, options) => {
          scope.__mostradas.push({ title, options: options ?? {} });
          return Promise.resolve();
        };
      });
      await cdp.send("ServiceWorker.deliverPushMessage", {
        origin: new URL(member.url()).origin,
        registrationId,
        data: JSON.stringify({ title: "APEX", body: "Tu plan vence pronto.", url: "/mi/pagos" }),
      });
      const mostradas = (): Promise<{ title: string; options: NotificationOptions }[]> =>
        worker.evaluate(() => (globalThis as unknown as { __mostradas: { title: string; options: NotificationOptions }[] }).__mostradas);
      await expect.poll(async () => (await mostradas()).length, { timeout: 15_000 }).toBe(1);
      const [notificacion] = await mostradas();
      expect(notificacion?.title).toBe("APEX");
      expect(notificacion?.options).toMatchObject({ body: "Tu plan vence pronto.", icon: ICON_PATH, data: { url: "/mi/pagos" } });
      // El icono es del mismo origen y Nginx lo sirve con 200: la CSP de sw.js (`img-src 'self'`) lo permite. El Chromium sin cabeza no lo pinta.
      expect(await member.evaluate(async (icon) => (await fetch(icon)).status, ICON_PATH)).toBe(200);
      expect(errores.filter((texto) => /Content Security Policy|Refused to load/i.test(texto))).toEqual([]);

      // 4. Recargar conserva «Activas»; desactivar da de baja en el api.
      await member.reload();
      await expect(member.getByTestId("push-state")).toHaveText("Activas");
      const baja = member.waitForResponse((response) => new URL(response.url()).pathname === "/api/v1/me/push-subscription" && response.request().method() === "DELETE");
      await member.getByRole("button", { name: "Desactivar notificaciones" }).click();
      expect((await baja).status()).toBe(204);
      await expect(member.getByTestId("push-state")).toHaveText("No activadas");
      await expect(member.getByRole("switch", { name: PUSH_SWITCH })).toBeDisabled();
      expect(await axeViolations(member)).toEqual([]);
      await context.close();
    } finally {
      for (const contexto of contextos) await limpiar(() => contexto.close());
      if (socio) await limpiar(() => darDeBajaSocio(page, (socio as SocioDePortal).id));
    }
    if (fallos[0]) throw fallos[0];
  });
});
