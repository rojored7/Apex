// S10-F5 · US-194 (S10-D45): el push web desde el navegador. Sin red y sin DOM de React: lo usa `PushToggle`.
// - NADA ocurre hasta que el socio activa (un gesto): detectar, leer el permiso o mirar si ya hay una suscripción no registra
//   /sw.js ni pide permiso. La suscripción de una visita anterior se lee con `getRegistration`, que no registra nada.
// - Activar: permiso, registro de /sw.js con alcance /mi, llave pública VAPID (la entrega quien llama) y suscripción.
//   El permiso se pide primero y sin esperas antes: Safari exige que salga del gesto.
// - NUNCA se escribe el endpoint ni las llaves en la consola ni en un error: son del navegador del socio.
import { z } from "zod";

export const PUSH_SW_URL = "/sw.js";
/** El service worker solo controla el portal; el script vive en la raíz porque Nginx lo sirve ahí con su propia CSP. */
export const PUSH_SW_SCOPE = "/mi";

export type PushCapability = { kind: "supported" } | { kind: "unsupported"; reason: "no-push" | "ios-not-installed" };

export type PushRefusal = "denied" | "dismissed";

/** El socio no dio el permiso: bloqueado por el navegador (`denied`) o cerró la ventana sin elegir (`dismissed`). */
export class PushRefusedError extends Error {
  readonly refusal: PushRefusal;
  constructor(refusal: PushRefusal) {
    super(refusal === "denied" ? "Notificaciones bloqueadas" : "Permiso sin responder");
    this.name = "PushRefusedError";
    this.refusal = refusal;
  }
}

export class PushUnsupportedError extends Error {
  constructor() {
    super("Este navegador no admite notificaciones push");
    this.name = "PushUnsupportedError";
  }
}

const IPHONE = /iPhone|iPad|iPod/;
const IPAD_AS_MAC_TOUCH_POINTS = 1;

function isIos(): boolean {
  if (IPHONE.test(navigator.userAgent)) return true;
  // Un iPad moderno se presenta como Mac; se distingue por la pantalla táctil.
  return /Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > IPAD_AS_MAC_TOUCH_POINTS;
}

function isInstalledApp(): boolean {
  const standalone = (navigator as Navigator & { standalone?: boolean }).standalone === true;
  return standalone || window.matchMedia("(display-mode: standalone)").matches;
}

/** ¿Este navegador puede recibir push? En iPhone solo con la app instalada en la pantalla de inicio. */
export function detectPushCapability(): PushCapability {
  if (isIos() && !isInstalledApp()) return { kind: "unsupported", reason: "ios-not-installed" };
  const complete = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  return complete ? { kind: "supported" } : { kind: "unsupported", reason: "no-push" };
}

export function notificationPermission(): NotificationPermission {
  return "Notification" in window ? Notification.permission : "default";
}

/** La suscripción que este navegador ya tiene (de una visita anterior), sin registrar nada. */
export async function getBrowserSubscription(): Promise<PushSubscription | null> {
  if (detectPushCapability().kind !== "supported") return null;
  const registration = await navigator.serviceWorker.getRegistration(PUSH_SW_SCOPE);
  if (registration === undefined) return null;
  return registration.pushManager.getSubscription();
}

const BASE64_PAD = 4;

/** La llave pública VAPID (base64url) en los bytes que pide `PushManager.subscribe`. */
function applicationServerKey(publicKey: string): Uint8Array<ArrayBuffer> {
  const padding = "=".repeat((BASE64_PAD - (publicKey.length % BASE64_PAD)) % BASE64_PAD);
  const base64 = (publicKey + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(base64);
  const bytes = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

async function askPermission(): Promise<void> {
  const current = notificationPermission();
  if (current === "granted") return;
  if (current === "denied") throw new PushRefusedError("denied");
  const answer = await Notification.requestPermission();
  if (answer === "denied") throw new PushRefusedError("denied");
  if (answer !== "granted") throw new PushRefusedError("dismissed");
}

/**
 * Activa el push en este navegador. Debe llamarse desde un gesto del socio. `getPublicKey` trae la llave VAPID del api;
 * si falla, el error sube y no se suscribe. Devuelve la suscripción para darla de alta en el api.
 */
export async function enableBrowserPush(getPublicKey: () => Promise<string>): Promise<PushSubscription> {
  if (detectPushCapability().kind !== "supported") throw new PushUnsupportedError();
  await askPermission();
  const registration = await navigator.serviceWorker.register(PUSH_SW_URL, { scope: PUSH_SW_SCOPE });
  const publicKey = await getPublicKey();
  return registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: applicationServerKey(publicKey) });
}

const subscriptionBodySchema = z.object({
  endpoint: z.string().min(1),
  keys: z.object({ p256dh: z.string().min(1), auth: z.string().min(1) }),
});

export type SubscriptionBody = z.infer<typeof subscriptionBodySchema>;

/** El cuerpo de `POST /me/push-subscription`. Una suscripción sin llaves no se envía. */
export function toSubscriptionBody(subscription: PushSubscription): SubscriptionBody {
  const parsed = subscriptionBodySchema.safeParse(subscription.toJSON());
  // Ni el motivo de Zod ni el valor viajan en el error: llevan el endpoint.
  if (!parsed.success) throw new Error("La suscripción del navegador está incompleta");
  return parsed.data;
}

/** Cancela la suscripción en el navegador. */
export async function disableBrowserPush(subscription: PushSubscription): Promise<void> {
  const cancelled = await subscription.unsubscribe();
  if (!cancelled) throw new Error("El navegador no pudo cancelar la suscripción");
}

/**
 * SEC-M2: al cerrar sesión el socio deja de recibir avisos en este navegador. Si hay una suscripción, avisa al api con su
 * `endpoint` (`notifyApi`) y la cancela en el navegador. Mejor esfuerzo: nunca lanza ni bloquea el cierre de sesión.
 */
export async function releaseBrowserPush(notifyApi: (endpoint: string) => Promise<unknown>): Promise<void> {
  try {
    const current = await getBrowserSubscription();
    if (current === null) return;
    await notifyApi(current.endpoint).catch(() => undefined);
    await current.unsubscribe();
  } catch {
    // Sin permiso, sin service worker o sin red: el cierre de sesión sigue.
  }
}
