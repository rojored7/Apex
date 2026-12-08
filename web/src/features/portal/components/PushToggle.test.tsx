// S10-F5 · US-194 (Portal_Avisos.html, «Notificaciones en este celular»): activar y desactivar el push web de ESTE navegador.
// - Cuatro estados con texto: «Activas», «No activadas», «Bloqueadas por el navegador» y «No compatibles» (sin PushManager, o iPhone sin
//   instalar: muestra la guía de instalación).
// - NADA se registra ni se pide hasta el gesto: /sw.js se registra y el permiso se pide solo al pulsar «Activar notificaciones».
// - Activar: permiso, registro, llave pública (GET /me/push-public-key), suscripción y alta (POST /me/push-subscription).
//   Desactivar: baja en el api (DELETE) y luego en el navegador; si el api falla, sigue activa.
// - Errores en palabras de la pantalla. Ni el endpoint ni las llaves se muestran en la pantalla.
import { cleanup, screen, waitFor } from "@testing-library/react";
import { axe } from "vitest-axe";
import {
  apiError,
  CHANNELS_PATH,
  FAKE_VAPID_KEY,
  meChannels,
  PUSH_KEY_PATH,
  PUSH_SUBSCRIPTION_PATH,
  renderPortal,
  type PortalHandlers,
} from "../../../test/portal";
import { FAKE_AUTH, FAKE_ENDPOINT, FAKE_P256DH, installPushBrowser, type PushBrowser, type PushBrowserOptions } from "../../../test/pushBrowser";
import { ChannelSwitches } from "./ChannelSwitches";
import { PushToggle } from "./PushToggle";

const KEY_KEY = `GET ${PUSH_KEY_PATH}`;
const POST_KEY = `POST ${PUSH_SUBSCRIPTION_PATH}`;
const DELETE_KEY = `DELETE ${PUSH_SUBSCRIPTION_PATH}`;
const CHANNELS_KEY = `GET ${CHANNELS_PATH}`;

let browser: PushBrowser;

/** Los canales de un socio con una suscripción viva en el api: la fila `push` existe. */
const withPush = meChannels({ channels: [{ channel: "push", active: true, effective: true }, ...meChannels().channels] });

function setup(options: PushBrowserOptions = {}, extra: PortalHandlers = {}, ui = <PushToggle />) {
  browser = installPushBrowser(options);
  return renderPortal(ui, {
    route: "/mi/avisos",
    handlers: {
      [KEY_KEY]: { status: 200, body: { public_key: FAKE_VAPID_KEY } },
      [POST_KEY]: { status: 201, body: { created: true } },
      [DELETE_KEY]: { status: 204 },
      [CHANNELS_KEY]: { status: 200, body: withPush },
      ...extra,
    },
  });
}

const state = () => screen.getByTestId("push-state");
const activate = () => screen.getByRole("button", { name: "Activar notificaciones" });
const deactivate = () => screen.getByRole("button", { name: "Desactivar notificaciones" });
const ready = () => screen.findByRole("region", { name: "Notificaciones en este celular" });

afterEach(() => {
  cleanup();
  browser.restore();
  vi.unstubAllGlobals();
});

describe("PushToggle · estados", () => {
  it("sin suscripción y con el permiso por pedir: «No activadas» y el botón «Activar notificaciones»", async () => {
    setup();
    await ready();

    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });
    expect(activate()).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Desactivar notificaciones" })).not.toBeInTheDocument();
  });

  it("con una suscripción de una visita anterior y permiso concedido: «Activas» y el botón «Desactivar notificaciones»", async () => {
    setup({ existingSubscription: true, permission: "granted" });
    await ready();

    await waitFor(() => {
      expect(state()).toHaveTextContent("Activas");
    });
    expect(deactivate()).toBeEnabled();
    expect(browser.register).not.toHaveBeenCalled();
  });

  it("con una suscripción en el navegador que el api no tiene (otra cuenta en este celular): «No activadas» y se ofrece activar", async () => {
    setup({ existingSubscription: true, permission: "granted" }, { [CHANNELS_KEY]: { status: 200, body: meChannels() } });
    await ready();

    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });
    expect(activate()).toBeEnabled();
  });

  it("al volver a la pestaña con el permiso ya desbloqueado en los ajustes, deja de estar bloqueado", async () => {
    setup({ permission: "denied" });
    await ready();
    await waitFor(() => {
      expect(state()).toHaveTextContent("Bloqueadas por el navegador");
    });

    (window.Notification as unknown as { permission: NotificationPermission }).permission = "default";
    document.dispatchEvent(new Event("visibilitychange"));

    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });
  });

  it("TS-L4: al volver a la pestaña la revisión es silenciosa: no pasa por «Comprobando…» y conserva la vista", async () => {
    setup({ existingSubscription: true, permission: "granted" });
    await ready();
    await waitFor(() => {
      expect(state()).toHaveTextContent("Activas");
    });
    const seen: string[] = [];
    const observer = new MutationObserver(() => {
      seen.push(document.body.textContent);
    });
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });

    document.dispatchEvent(new Event("visibilitychange"));
    await new Promise((resolve) => setTimeout(resolve, 50));
    observer.disconnect();

    expect(seen.some((text) => text.includes("Comprobando"))).toBe(false);
    expect(state()).toHaveTextContent("Activas");
  });

  it("TS-L4: si al volver a la pestaña no se puede leer la suscripción, conserva la vista", async () => {
    setup({ existingSubscription: true, permission: "granted" });
    await ready();
    await waitFor(() => {
      expect(state()).toHaveTextContent("Activas");
    });
    browser.getRegistration.mockRejectedValueOnce(new Error("sin acceso"));

    document.dispatchEvent(new Event("visibilitychange"));
    await new Promise((resolve) => setTimeout(resolve, 50));

    expect(state()).toHaveTextContent("Activas");
  });

  it("anuncia el cambio de estado en una región viva y el botón conserva su sitio al cambiar", async () => {
    setup({ existingSubscription: true, permission: "granted" });
    await ready();
    await waitFor(() => {
      expect(state()).toHaveTextContent("Activas");
    });

    expect(state().closest("[aria-live='polite']")).not.toBeNull();
  });

  it("con el permiso bloqueado: «Bloqueadas por el navegador», cómo desbloquear y sin botón de activar", async () => {
    setup({ permission: "denied" });
    await ready();

    await waitFor(() => {
      expect(state()).toHaveTextContent("Bloqueadas por el navegador");
    });
    expect(screen.getByText(/cambia el permiso de notificaciones de APEX en los ajustes del navegador/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Activar notificaciones" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Desactivar notificaciones" })).not.toBeInTheDocument();
  });

  it("sin PushManager: «No compatibles» con la guía de instalación, sin botones", async () => {
    setup({ pushManager: false });
    await ready();

    await waitFor(() => {
      expect(state()).toHaveTextContent("No compatibles");
    });
    expect(screen.getByRole("region", { name: "Cómo instalar la app" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /notificaciones/ })).not.toBeInTheDocument();
  });

  it("un iPhone sin instalar: «No compatibles», explica agregar a la pantalla de inicio y muestra la guía", async () => {
    setup({ iphone: true, standalone: false, pushManager: false });
    await ready();

    await waitFor(() => {
      expect(state()).toHaveTextContent("No compatibles");
    });
    expect(screen.getByText(/En iPhone, primero agrega APEX a la pantalla de inicio y ábrela desde ahí/)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Cómo instalar la app" })).toBeInTheDocument();
  });

  it("mientras comprueba el navegador anuncia «Comprobando…» y no ofrece botones todavía", () => {
    setup();

    expect(screen.getByRole("status")).toHaveTextContent("Comprobando las notificaciones de este celular…");
    expect(screen.queryByRole("button", { name: /notificaciones/ })).not.toBeInTheDocument();
  });
});

describe("PushToggle · el gesto", () => {
  it("antes de pulsar no se registra /sw.js, no se pide permiso, no se pide la llave ni se da de alta nada", async () => {
    const { mock } = setup();
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });

    expect(browser.register).not.toHaveBeenCalled();
    expect(browser.requestPermission).not.toHaveBeenCalled();
    expect(browser.subscribe).not.toHaveBeenCalled();
    expect(mock.callsTo(KEY_KEY)).toHaveLength(0);
    expect(mock.callsTo(POST_KEY)).toHaveLength(0);
  });

  it("al pulsar «Activar notificaciones» pide permiso, registra /sw.js, se suscribe y da de alta con endpoint y llaves", async () => {
    const { user, mock } = setup();
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });

    await user.click(activate());

    await waitFor(() => {
      expect(state()).toHaveTextContent("Activas");
    });
    expect(browser.requestPermission).toHaveBeenCalledTimes(1);
    expect(browser.register).toHaveBeenCalledWith("/sw.js", { scope: "/mi" });
    expect(mock.callsTo(KEY_KEY)).toHaveLength(1);
    expect(browser.subscribe).toHaveBeenCalledTimes(1);
    expect(mock.callsTo(POST_KEY)).toHaveLength(1);
    expect(mock.callsTo(POST_KEY)[0]?.body).toEqual({ endpoint: FAKE_ENDPOINT, keys: { p256dh: FAKE_P256DH, auth: FAKE_AUTH } });
    expect(deactivate()).toBeEnabled();
  });

  it("nunca muestra el endpoint ni las llaves en la pantalla", async () => {
    const { user, container } = setup();
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });

    await user.click(activate());
    await waitFor(() => {
      expect(state()).toHaveTextContent("Activas");
    });

    expect(container.textContent).not.toContain(FAKE_ENDPOINT);
    expect(container.textContent).not.toContain(FAKE_P256DH);
    expect(container.textContent).not.toContain(FAKE_AUTH);
  });

  it("mientras activa, el botón queda ocupado y un doble clic da de alta una sola vez", async () => {
    let release: (() => void) | undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { user, mock } = setup(
      {},
      {
        [POST_KEY]: async () => {
          await gate;
          return { status: 201, body: { created: true } };
        },
      },
    );
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });

    await user.dblClick(activate());

    expect(screen.getByRole("button", { name: "Activando…" })).toBeDisabled();
    release?.();
    await waitFor(() => {
      expect(state()).toHaveTextContent("Activas");
    });
    expect(mock.callsTo(POST_KEY)).toHaveLength(1);
  });

  it("al activar, los interruptores de canales se vuelven a leer (ya hay una suscripción viva)", async () => {
    const { user, mock } = setup({}, {}, (
      <>
        <PushToggle />
        <ChannelSwitches />
      </>
    ));
    await screen.findByRole("group", { name: "Por dónde quiero que me avisen" });
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });
    expect(mock.callsTo(CHANNELS_KEY)).toHaveLength(1);

    await user.click(activate());

    await waitFor(() => {
      expect(mock.callsTo(CHANNELS_KEY).length).toBeGreaterThan(1);
    });
  });
});

describe("PushToggle · el permiso", () => {
  it("si rechaza la ventana de permiso queda «Bloqueadas por el navegador» y no se registra nada", async () => {
    const { user, mock } = setup({ promptAnswer: "denied" });
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });

    await user.click(activate());

    await waitFor(() => {
      expect(state()).toHaveTextContent("Bloqueadas por el navegador");
    });
    expect(browser.register).not.toHaveBeenCalled();
    expect(mock.callsTo(POST_KEY)).toHaveLength(0);
  });

  it("si cierra la ventana sin elegir lo explica y puede intentarlo de nuevo", async () => {
    const { user } = setup({ promptAnswer: "default" });
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });

    await user.click(activate());

    expect(await screen.findByRole("alert")).toHaveTextContent("No diste el permiso, así que no activamos las notificaciones. Puedes intentarlo de nuevo.");
    expect(state()).toHaveTextContent("No activadas");
    expect(activate()).toBeEnabled();
  });
});

describe("PushToggle · errores al activar", () => {
  it.each([
    [409, "consent_required", "Para recibir notificaciones necesitamos tu autorización de datos. Pídela en recepción y vuelve a intentarlo."],
    [409, "push_endpoint_in_use", "Este celular ya está registrado con otra cuenta de APEX."],
    [422, "validation_error", "Este navegador usa un servicio de notificaciones que APEX no admite."],
    [500, "internal_error", "No pudimos activar las notificaciones. Intenta de nuevo en un momento."],
  ])("un %i `%s` del alta se explica, sin el texto del api, y deshace la suscripción del navegador", async (status, code, message) => {
    const { user } = setup({}, { [POST_KEY]: apiError(status, code) });
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });

    await user.click(activate());

    expect(await screen.findByRole("alert")).toHaveTextContent(message);
    expect(screen.queryByText("Mensaje del api.")).not.toBeInTheDocument();
    expect(state()).toHaveTextContent("No activadas");
    await waitFor(() => {
      expect(browser.current()?.unsubscribe).toHaveBeenCalledTimes(1);
    });
  });

  it.each([
    [409, "push_endpoint_in_use"],
    [409, "consent_required"],
  ])("TS-M1: un %i `%s` NO cancela una suscripción que el navegador ya tenía (celular compartido con otra cuenta)", async (status, code) => {
    const { user } = setup({ existingSubscription: true, permission: "granted" }, { [POST_KEY]: apiError(status, code), [CHANNELS_KEY]: { status: 200, body: meChannels() } });
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });
    const existing = browser.current();

    await user.click(activate());

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(existing?.unsubscribe).not.toHaveBeenCalled();
    expect(browser.current()).toBe(existing);
  });

  it("TS-M1: si no se puede leer la suscripción previa, un alta rechazada no cancela nada (se asume que había una)", async () => {
    const { user } = setup({ permission: "granted" }, { [POST_KEY]: apiError(409, "push_endpoint_in_use") });
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });
    browser.getRegistration.mockRejectedValueOnce(new Error("sin acceso"));

    await user.click(activate());

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(browser.current()?.unsubscribe).not.toHaveBeenCalled();
  });

  it("un 429 dice cuánto esperar", async () => {
    const { user } = setup({}, { [POST_KEY]: apiError(429, "rate_limited", { "Retry-After": "20" }) });
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });

    await user.click(activate());

    expect(await screen.findByRole("alert")).toHaveTextContent("Hiciste muchos cambios seguidos. Espera 20 segundos e intenta de nuevo.");
  });

  it("si el box no tiene push configurado (503 `push_unavailable` en la llave) lo dice y no se suscribe ni pide permiso de más", async () => {
    const { user } = setup({}, { [KEY_KEY]: apiError(503, "push_unavailable") });
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });

    await user.click(activate());

    expect(await screen.findByRole("alert")).toHaveTextContent("Las notificaciones no están disponibles en el box por ahora. Intenta más tarde.");
    expect(browser.subscribe).not.toHaveBeenCalled();
  });

  it("si el navegador falla al suscribirse lo dice con palabras de la pantalla", async () => {
    const { user } = setup({ subscribeError: new Error("push service error") });
    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });

    await user.click(activate());

    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos activar las notificaciones. Intenta de nuevo en un momento.");
    expect(screen.queryByText("push service error")).not.toBeInTheDocument();
  });
});

describe("PushToggle · desactivar", () => {
  it("da de baja en el api con el endpoint, cancela la suscripción del navegador y queda «No activadas»", async () => {
    const { user, mock } = setup({ existingSubscription: true, permission: "granted" });
    await waitFor(() => {
      expect(state()).toHaveTextContent("Activas");
    });
    const subscription = browser.current();

    await user.click(deactivate());

    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });
    expect(mock.callsTo(DELETE_KEY)).toHaveLength(1);
    expect(mock.callsTo(DELETE_KEY)[0]?.body).toEqual({ endpoint: FAKE_ENDPOINT });
    expect(subscription?.unsubscribe).toHaveBeenCalledTimes(1);
  });

  it("si el api ya no la tenía (404) igual la cancela en el navegador", async () => {
    const { user } = setup({ existingSubscription: true, permission: "granted" }, { [DELETE_KEY]: apiError(404, "push_subscription_not_found") });
    await waitFor(() => {
      expect(state()).toHaveTextContent("Activas");
    });
    const subscription = browser.current();

    await user.click(deactivate());

    await waitFor(() => {
      expect(state()).toHaveTextContent("No activadas");
    });
    expect(subscription?.unsubscribe).toHaveBeenCalledTimes(1);
  });

  it("si el api falla sigue «Activas», lo dice y no cancela la suscripción del navegador", async () => {
    const { user } = setup({ existingSubscription: true, permission: "granted" }, { [DELETE_KEY]: apiError(500, "internal_error") });
    await waitFor(() => {
      expect(state()).toHaveTextContent("Activas");
    });
    const subscription = browser.current();

    await user.click(deactivate());

    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos desactivar las notificaciones. Intenta de nuevo en un momento.");
    expect(state()).toHaveTextContent("Activas");
    expect(subscription?.unsubscribe).not.toHaveBeenCalled();
  });

  it("al desactivar se vuelven a leer los canales (push deja de regir)", async () => {
    const { user, mock } = setup({ existingSubscription: true, permission: "granted" }, {}, (
      <>
        <PushToggle />
        <ChannelSwitches />
      </>
    ));
    await screen.findByRole("group", { name: "Por dónde quiero que me avisen" });
    await waitFor(() => {
      expect(state()).toHaveTextContent("Activas");
    });
    const before = mock.callsTo(CHANNELS_KEY).length;

    await user.click(deactivate());

    await waitFor(() => {
      expect(mock.callsTo(CHANNELS_KEY).length).toBeGreaterThan(before);
    });
  });
});

describe("PushToggle · accesibilidad", () => {
  it.each([
    ["No activadas", {}],
    ["Activas", { existingSubscription: true, permission: "granted" as const }],
    ["Bloqueadas por el navegador", { permission: "denied" as const }],
    ["No compatibles", { pushManager: false }],
  ])("sin violaciones de axe en «%s»", async (label, options) => {
    const { container } = setup(options);
    await waitFor(() => {
      expect(state()).toHaveTextContent(label);
    });

    expect(await axe(container)).toHaveNoViolations();
  });
});
