// S10-F5 (US-194; S10-D45): el push web desde el navegador, sin red ni DOM.
// - NADA ocurre hasta que el socio activa: detectar, leer el permiso o mirar si ya hay suscripción no registra /sw.js ni pide permiso.
// - Activar (el gesto): permiso, registro de /sw.js con alcance /mi, llave pública VAPID y suscripción (`userVisibleOnly`).
// - Sin permiso no se registra nada; un fallo de la llave o de la suscripción se propaga.
// - El cuerpo del alta lleva endpoint y las dos llaves; ni el endpoint ni las llaves se escriben en la consola.
import { FAKE_AUTH, FAKE_ENDPOINT, FAKE_P256DH, installPushBrowser, type PushBrowser } from "../../../test/pushBrowser";
import {
  detectPushCapability,
  disableBrowserPush,
  enableBrowserPush,
  getBrowserSubscription,
  notificationPermission,
  PUSH_SW_SCOPE,
  PUSH_SW_URL,
  PushRefusedError,
  toSubscriptionBody,
} from "./push";

const KEY = "BEl62iUYgUivxIkv69yViEuiBIa-Ib9-SkvMeAtA3LFgDzkrxZJjSgSnfckjBJuBkr3qBUYIHBQFLXYp5Nksh8U";
const getKey = () => Promise.resolve(KEY);

let browser: PushBrowser;

afterEach(() => {
  browser.restore();
  vi.restoreAllMocks();
});

describe("detectPushCapability", () => {
  it("con service worker, PushManager y Notification es compatible", () => {
    browser = installPushBrowser();

    expect(detectPushCapability()).toEqual({ kind: "supported" });
  });

  it("sin PushManager no es compatible", () => {
    browser = installPushBrowser({ pushManager: false });

    expect(detectPushCapability()).toEqual({ kind: "unsupported", reason: "no-push" });
  });

  it("sin service worker no es compatible", () => {
    browser = installPushBrowser({ serviceWorker: false });

    expect(detectPushCapability()).toEqual({ kind: "unsupported", reason: "no-push" });
  });

  it("un iPhone con Safari sin instalar no es compatible y pide instalar la app", () => {
    browser = installPushBrowser({ iphone: true, standalone: false, pushManager: false });

    expect(detectPushCapability()).toEqual({ kind: "unsupported", reason: "ios-not-installed" });
  });

  it("un iPhone con la app instalada (pantalla de inicio) sí es compatible", () => {
    browser = installPushBrowser({ iphone: true, standalone: true });

    expect(detectPushCapability()).toEqual({ kind: "supported" });
  });
});

describe("antes del gesto no se hace nada", () => {
  it("detectar, leer el permiso y mirar la suscripción no registran /sw.js ni piden permiso", async () => {
    browser = installPushBrowser();

    detectPushCapability();
    notificationPermission();
    await getBrowserSubscription();

    expect(browser.register).not.toHaveBeenCalled();
    expect(browser.requestPermission).not.toHaveBeenCalled();
    expect(browser.subscribe).not.toHaveBeenCalled();
  });

  it("sin suscripción previa, getBrowserSubscription da null", async () => {
    browser = installPushBrowser();

    await expect(getBrowserSubscription()).resolves.toBeNull();
  });

  it("con una suscripción de una visita anterior la devuelve", async () => {
    browser = installPushBrowser({ existingSubscription: true, permission: "granted" });

    const subscription = await getBrowserSubscription();

    expect(subscription?.endpoint).toBe(FAKE_ENDPOINT);
    expect(browser.register).not.toHaveBeenCalled();
  });

  it("sin compatibilidad, getBrowserSubscription da null sin lanzar", async () => {
    browser = installPushBrowser({ pushManager: false, serviceWorker: false });

    await expect(getBrowserSubscription()).resolves.toBeNull();
  });

  it("notificationPermission refleja el permiso del navegador, y «default» sin Notification", () => {
    browser = installPushBrowser({ permission: "denied" });
    expect(notificationPermission()).toBe("denied");
    browser.restore();

    browser = installPushBrowser({ permission: "granted" });
    expect(notificationPermission()).toBe("granted");
  });
});

describe("enableBrowserPush", () => {
  it("pide permiso, registra /sw.js con alcance /mi, pide la llave y se suscribe, en ese orden", async () => {
    browser = installPushBrowser();
    const order: string[] = [];
    browser.requestPermission.mockImplementationOnce(() => {
      order.push("permiso");
      return Promise.resolve("granted" as const);
    });
    browser.register.mockImplementationOnce(() => {
      order.push("registro");
      return Promise.resolve({ pushManager: { subscribe: browser.subscribe, getSubscription: () => Promise.resolve(null) } });
    });

    const subscription = await enableBrowserPush(() => {
      order.push("llave");
      return Promise.resolve(KEY);
    });

    expect(order).toEqual(["permiso", "registro", "llave"]);
    expect(browser.register).toHaveBeenCalledWith(PUSH_SW_URL, { scope: PUSH_SW_SCOPE });
    expect(PUSH_SW_URL).toBe("/sw.js");
    expect(PUSH_SW_SCOPE).toBe("/mi");
    expect(browser.subscribe).toHaveBeenCalledTimes(1);
    expect(subscription.endpoint).toBe(FAKE_ENDPOINT);
  });

  it("se suscribe con userVisibleOnly y la llave pública VAPID convertida a bytes", async () => {
    browser = installPushBrowser();

    await enableBrowserPush(getKey);

    const options = browser.subscribe.mock.calls[0]?.[0];
    expect(options?.userVisibleOnly).toBe(true);
    const bytes = new Uint8Array(options?.applicationServerKey as ArrayBuffer);
    expect(bytes).toHaveLength(65);
    expect(bytes[0]).toBe(0x04);
  });

  it("si el permiso ya estaba concedido no vuelve a preguntar", async () => {
    browser = installPushBrowser({ permission: "granted" });

    await enableBrowserPush(getKey);

    expect(browser.requestPermission).not.toHaveBeenCalled();
    expect(browser.register).toHaveBeenCalledTimes(1);
  });

  it("con el permiso bloqueado no registra nada y avisa «denied»", async () => {
    browser = installPushBrowser({ permission: "denied" });

    await expect(enableBrowserPush(getKey)).rejects.toMatchObject({ refusal: "denied" });

    expect(browser.requestPermission).not.toHaveBeenCalled();
    expect(browser.register).not.toHaveBeenCalled();
  });

  it("si el socio rechaza la ventana de permiso, «denied» y nada registrado", async () => {
    browser = installPushBrowser({ promptAnswer: "denied" });

    const failure = await enableBrowserPush(getKey).catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(PushRefusedError);
    expect(failure).toMatchObject({ refusal: "denied" });
    expect(browser.register).not.toHaveBeenCalled();
  });

  it("si cierra la ventana sin elegir, «dismissed» y nada registrado", async () => {
    browser = installPushBrowser({ promptAnswer: "default" });

    await expect(enableBrowserPush(getKey)).rejects.toMatchObject({ refusal: "dismissed" });

    expect(browser.register).not.toHaveBeenCalled();
  });

  it("si la llave pública falla, el error se propaga y no se suscribe", async () => {
    browser = installPushBrowser();

    await expect(enableBrowserPush(() => Promise.reject(new Error("sin llave")))).rejects.toThrow("sin llave");

    expect(browser.subscribe).not.toHaveBeenCalled();
  });

  it("si el navegador no puede suscribirse, el error se propaga", async () => {
    browser = installPushBrowser({ subscribeError: new Error("servicio de push no disponible") });

    await expect(enableBrowserPush(getKey)).rejects.toThrow("servicio de push no disponible");
  });

  it("sin compatibilidad no intenta nada", async () => {
    browser = installPushBrowser({ pushManager: false });

    await expect(enableBrowserPush(getKey)).rejects.toThrow();

    expect(browser.requestPermission).not.toHaveBeenCalled();
    expect(browser.register).not.toHaveBeenCalled();
  });
});

describe("toSubscriptionBody y disableBrowserPush", () => {
  it("el cuerpo del alta lleva el endpoint y las dos llaves", async () => {
    browser = installPushBrowser();
    const subscription = await enableBrowserPush(getKey);

    expect(toSubscriptionBody(subscription)).toEqual({ endpoint: FAKE_ENDPOINT, keys: { p256dh: FAKE_P256DH, auth: FAKE_AUTH } });
  });

  it("una suscripción sin llaves no se envía", () => {
    browser = installPushBrowser();
    const broken = { endpoint: FAKE_ENDPOINT, toJSON: () => ({ endpoint: FAKE_ENDPOINT }) } as unknown as PushSubscription;

    expect(() => toSubscriptionBody(broken)).toThrow();
  });

  it("dar de baja en el navegador cancela la suscripción", async () => {
    browser = installPushBrowser({ existingSubscription: true, permission: "granted" });
    const subscription = await getBrowserSubscription();

    await disableBrowserPush(subscription as PushSubscription);

    expect(browser.current()?.unsubscribe).toHaveBeenCalledTimes(1);
  });

  it("si el navegador no logra cancelar, avisa", async () => {
    browser = installPushBrowser({ existingSubscription: true, permission: "granted" });
    const subscription = (await getBrowserSubscription()) as unknown as { unsubscribe: { mockResolvedValueOnce: (value: boolean) => void } };
    subscription.unsubscribe.mockResolvedValueOnce(false);

    await expect(disableBrowserPush(subscription as unknown as PushSubscription)).rejects.toThrow();
  });
});

describe("nada del push se escribe en la consola", () => {
  it("ni el endpoint ni las llaves salen por console en todo el recorrido", async () => {
    browser = installPushBrowser();
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((method) => vi.spyOn(console, method).mockImplementation(() => undefined));

    const subscription = await enableBrowserPush(getKey);
    toSubscriptionBody(subscription);
    await disableBrowserPush(subscription);

    const printed = spies.flatMap((spy) => spy.mock.calls.map((call) => call.map(String).join(" "))).join(" ");
    expect(printed).not.toContain(FAKE_ENDPOINT);
    expect(printed).not.toContain(FAKE_P256DH);
    expect(printed).not.toContain(FAKE_AUTH);
  });
});
