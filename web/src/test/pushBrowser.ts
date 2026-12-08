// S10-F5 (US-194): un navegador simulado para el push web. Instala `navigator.serviceWorker`, `PushManager`, `Notification`
// y el agente de usuario, y deja los espías a la vista: `register` (el registro de /sw.js), `requestPermission` (la ventana
// de permiso), `subscribe` y `unsubscribe`. Nada de esto toca la red: el endpoint es ficticio y no sale de la prueba.
import { vi, type Mock } from "vitest";

export const FAKE_ENDPOINT = "https://push.example.test/send/abc123";
export const FAKE_P256DH = "BPfakeP256dhKeyForTestsOnly";
export const FAKE_AUTH = "fakeAuthSecret";
export const IPHONE_UA =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1";

export interface FakeSubscription {
  endpoint: string;
  toJSON: () => { endpoint: string; keys: { p256dh: string; auth: string } };
  unsubscribe: Mock<() => Promise<boolean>>;
}

export interface PushBrowserOptions {
  /** `Notification.permission` al empezar. */
  permission?: NotificationPermission;
  /** Lo que contesta la ventana de permiso. */
  promptAnswer?: NotificationPermission;
  /** Sin `PushManager` (iPhone sin instalar, navegadores viejos). */
  pushManager?: boolean;
  serviceWorker?: boolean;
  /** Un iPhone; con `standalone` falso es Safari sin instalar. */
  iphone?: boolean;
  standalone?: boolean;
  /** Una suscripción que el navegador ya tiene de una visita anterior. */
  existingSubscription?: boolean;
  /** Hace fallar `pushManager.subscribe`. */
  subscribeError?: Error;
}

export interface PushBrowser {
  register: Mock<(url: string, options?: { scope?: string }) => Promise<unknown>>;
  getRegistration: Mock<(url?: string) => Promise<unknown>>;
  requestPermission: Mock<() => Promise<NotificationPermission>>;
  subscribe: Mock<(options: { userVisibleOnly: boolean; applicationServerKey: BufferSource }) => Promise<FakeSubscription>>;
  /** La suscripción viva del navegador (o `null`). */
  current: () => FakeSubscription | null;
  restore: () => void;
}

function fakeSubscription(): FakeSubscription {
  const subscription: FakeSubscription = {
    endpoint: FAKE_ENDPOINT,
    toJSON: () => ({ endpoint: FAKE_ENDPOINT, keys: { p256dh: FAKE_P256DH, auth: FAKE_AUTH } }),
    unsubscribe: vi.fn(() => Promise.resolve(true)),
  };
  return subscription;
}

type Saved = [object, string, PropertyDescriptor | undefined];
const saved: Saved[] = [];

function define(target: object, key: string, value: unknown): void {
  saved.push([target, key, Object.getOwnPropertyDescriptor(target, key)]);
  Object.defineProperty(target, key, { configurable: true, writable: true, value });
}

function remove(target: object, key: string): void {
  saved.push([target, key, Object.getOwnPropertyDescriptor(target, key)]);
  Reflect.deleteProperty(target, key);
}

export function installPushBrowser(options: PushBrowserOptions = {}): PushBrowser {
  const { permission = "default", promptAnswer = "granted", pushManager = true, serviceWorker = true, iphone = false, standalone = false, existingSubscription = false, subscribeError } = options;
  let subscription: FakeSubscription | null = existingSubscription ? fakeSubscription() : null;
  const notification = { permission };
  const requestPermission = vi.fn(() => {
    notification.permission = promptAnswer;
    return Promise.resolve(promptAnswer);
  });
  const subscribe = vi.fn(() => {
    if (subscribeError) return Promise.reject(subscribeError);
    // Como el navegador real: si ya hay una suscripción para esa llave, `subscribe` devuelve la misma.
    subscription ??= fakeSubscription();
    return Promise.resolve(subscription);
  });
  const registration = {
    pushManager: {
      subscribe,
      getSubscription: () => Promise.resolve(subscription),
    },
  };
  const register = vi.fn(() => Promise.resolve(registration));
  const getRegistration = vi.fn(() => Promise.resolve(existingSubscription || subscription ? registration : undefined));

  define(navigator, "userAgent", iphone ? IPHONE_UA : "Mozilla/5.0 (Linux; Android 14) Chrome/124.0 Mobile Safari/537.36");
  define(navigator, "standalone", standalone);
  define(window, "matchMedia", (query: string) => ({ matches: standalone && query.includes("standalone"), media: query, addEventListener: () => undefined, removeEventListener: () => undefined }));
  if (serviceWorker) define(navigator, "serviceWorker", { register, getRegistration });
  else remove(navigator, "serviceWorker");
  if (pushManager) define(window, "PushManager", vi.fn());
  else remove(window, "PushManager");
  define(window, "Notification", Object.assign(notification, { requestPermission }));

  return {
    register,
    getRegistration,
    requestPermission,
    subscribe,
    current: () => subscription,
    restore: () => {
      for (const [target, key, descriptor] of saved.splice(0).reverse()) {
        if (descriptor) Object.defineProperty(target, key, descriptor);
        else Reflect.deleteProperty(target, key);
      }
    },
  };
}
