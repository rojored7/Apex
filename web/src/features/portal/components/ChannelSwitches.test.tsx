// S10-F5 · US-193 (Portal_Avisos.html, «Por dónde quiero que me avisen»): tres interruptores sobre GET y PATCH /me/channels.
// - Push, Correo y WhatsApp del box; PATCH de a UNO (`{channel, active}`); el valor que se pinta es el que devuelve el api, sin adivinar.
// - Push solo se enciende con una suscripción viva: sin la fila `push` el interruptor está apagado y dice cómo activarlo.
// - Sin autorización de datos ningún canal rige: se explica y se pide en recepción. El portal NUNCA ofrece otorgarla (S10-D37).
// - Errores en palabras de la pantalla: 409 `consent_required`, 429 con la espera, 5xx; carga con estado anunciado y Reintentar.
import { cleanup, screen, waitFor } from "@testing-library/react";
import { axe } from "vitest-axe";
import { apiError, CHANNELS_PATH, meChannels, renderPortal, type PortalHandlers } from "../../../test/portal";
import { ChannelSwitches } from "./ChannelSwitches";

const GET_KEY = `GET ${CHANNELS_PATH}`;
const PATCH_KEY = `PATCH ${CHANNELS_PATH}`;

const withPush = (active = true) =>
  meChannels({
    channels: [
      { channel: "push", active, effective: active },
      { channel: "email", active: false, effective: false },
      { channel: "whatsapp_link", active: true, effective: true },
    ],
  });

function setup(extra: PortalHandlers = {}, channels = meChannels()) {
  return renderPortal(<ChannelSwitches />, {
    route: "/mi/avisos",
    handlers: { [GET_KEY]: { status: 200, body: channels }, ...extra },
  });
}

const push = () => screen.getByRole("switch", { name: "Notificación en el celular (push)" });
const email = () => screen.getByRole("switch", { name: "Correo" });
const whatsapp = () => screen.getByRole("switch", { name: "WhatsApp del box (lo envía el coach)" });
const ready = () => screen.findByRole("group", { name: "Por dónde quiero que me avisen" });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ChannelSwitches · lectura", () => {
  it("muestra los tres interruptores con el valor de cada canal", async () => {
    setup();
    await ready();

    expect(screen.getAllByRole("switch")).toHaveLength(3);
    expect(email()).toHaveAttribute("aria-checked", "false");
    expect(whatsapp()).toHaveAttribute("aria-checked", "true");
    expect(push()).toHaveAttribute("aria-checked", "false");
  });

  it("con una suscripción viva, push trae su valor y se puede cambiar", async () => {
    setup({}, withPush(true));
    await ready();

    expect(push()).toHaveAttribute("aria-checked", "true");
    expect(push()).toBeEnabled();
  });

  it("sin suscripción viva, push queda apagado, deshabilitado y explica cómo activarlo", async () => {
    setup();
    await ready();

    expect(push()).toHaveAttribute("aria-disabled", "true");
    expect(push()).toHaveAccessibleDescription(/Notificaciones en este celular/);
  });

  it("explica que los avisos de vencimiento siempre llegan por algún canal", async () => {
    setup();
    await ready();

    expect(screen.getByText("Los avisos de vencimiento siempre llegan por algún canal; lo que eliges es cuál.")).toBeInTheDocument();
  });

  it("mientras carga anuncia «Cargando tus canales…» y marca la zona como ocupada", () => {
    setup();

    expect(screen.getByRole("status")).toHaveTextContent("Cargando tus canales…");
    expect(document.querySelector("[aria-busy='true']")).not.toBeNull();
  });

  it("un fallo de lectura dice qué pasó, sin el texto del api, y «Reintentar» vuelve a pedirlo", async () => {
    let calls = 0;
    const { user } = setup({
      [GET_KEY]: () => {
        calls += 1;
        return calls === 1 ? apiError(500, "internal_error") : { status: 200, body: meChannels() };
      },
    });

    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cargar tus canales. Intenta de nuevo en un momento.");
    expect(screen.queryByText("Mensaje del api.")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reintentar" }));

    await ready();
    expect(screen.getAllByRole("switch")).toHaveLength(3);
  });

  it("un 403 dice que la cuenta no es de un socio y no ofrece Reintentar", async () => {
    setup({ [GET_KEY]: apiError(403, "forbidden") });

    expect(await screen.findByRole("alert")).toHaveTextContent("Esta cuenta no tiene un perfil de socio.");
    expect(screen.queryByRole("button", { name: "Reintentar" })).not.toBeInTheDocument();
  });
});

describe("ChannelSwitches · cambiar un canal", () => {
  it("encender el correo manda solo `{channel, active}` y pinta lo que devuelve el api", async () => {
    const { user, mock } = setup({
      [PATCH_KEY]: {
        status: 200,
        body: meChannels({
          channels: [
            { channel: "email", active: true, effective: true },
            { channel: "whatsapp_link", active: true, effective: true },
          ],
        }),
      },
    });
    await ready();

    await user.click(email());

    await waitFor(() => {
      expect(email()).toHaveAttribute("aria-checked", "true");
    });
    expect(mock.callsTo(PATCH_KEY)).toHaveLength(1);
    expect(mock.callsTo(PATCH_KEY)[0]?.body).toEqual({ channel: "email", active: true });
  });

  it("apagar WhatsApp manda `active: false`", async () => {
    const { user, mock } = setup({
      [PATCH_KEY]: {
        status: 200,
        body: meChannels({
          channels: [
            { channel: "email", active: false, effective: false },
            { channel: "whatsapp_link", active: false, effective: false },
          ],
        }),
      },
    });
    await ready();

    await user.click(whatsapp());

    await waitFor(() => {
      expect(whatsapp()).toHaveAttribute("aria-checked", "false");
    });
    expect(mock.callsTo(PATCH_KEY)[0]?.body).toEqual({ channel: "whatsapp_link", active: false });
  });

  it("apagar push (con suscripción viva) manda `{channel: push, active: false}`", async () => {
    const { user, mock } = setup({ [PATCH_KEY]: { status: 200, body: withPush(false) } }, withPush(true));
    await ready();

    await user.click(push());

    await waitFor(() => {
      expect(push()).toHaveAttribute("aria-checked", "false");
    });
    expect(mock.callsTo(PATCH_KEY)[0]?.body).toEqual({ channel: "push", active: false });
  });

  it("mientras guarda, el interruptor queda ocupado y un doble clic manda una sola petición", async () => {
    let release: (() => void) | undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { user, mock } = setup({
      [PATCH_KEY]: async () => {
        await gate;
        return { status: 200, body: meChannels() };
      },
    });
    await ready();

    await user.dblClick(email());

    expect(email()).toHaveAttribute("aria-busy", "true");
    release?.();
    await waitFor(() => {
      expect(email()).not.toHaveAttribute("aria-busy", "true");
    });
    expect(mock.callsTo(PATCH_KEY)).toHaveLength(1);
  });

  it("un 409 de autorización lo explica y el interruptor no cambia", async () => {
    const { user } = setup({ [PATCH_KEY]: apiError(409, "consent_required") });
    await ready();

    await user.click(email());

    expect(await screen.findByRole("alert")).toHaveTextContent("Para activar este aviso necesitamos tu autorización de datos. Pídela en recepción y vuelve a intentarlo.");
    expect(email()).toHaveAttribute("aria-checked", "false");
    expect(screen.queryByText("Mensaje del api.")).not.toBeInTheDocument();
  });

  it("un 429 dice cuánto esperar", async () => {
    const { user } = setup({ [PATCH_KEY]: apiError(429, "rate_limited", { "Retry-After": "30" }) });
    await ready();

    await user.click(email());

    expect(await screen.findByRole("alert")).toHaveTextContent("Hiciste muchos cambios seguidos. Espera 30 segundos e intenta de nuevo.");
  });

  it("un fallo del servidor lo dice en palabras de la pantalla y el siguiente intento borra el aviso", async () => {
    let calls = 0;
    const { user } = setup({
      [PATCH_KEY]: () => {
        calls += 1;
        return calls === 1 ? apiError(500, "internal_error") : { status: 200, body: meChannels() };
      },
    });
    await ready();

    await user.click(email());
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos guardar el cambio. Intenta de nuevo en un momento.");
    await user.click(email());

    await waitFor(() => {
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });
  });
});

describe("ChannelSwitches · sin autorización de datos", () => {
  it("lo explica, pide la autorización en recepción y deja los interruptores quietos", async () => {
    setup({}, meChannels({ has_consent: false }));
    await ready();

    expect(screen.getByRole("note")).toHaveTextContent("Todavía no tenemos tu autorización de datos, así que no podemos enviarte avisos. Pídela en recepción.");
    for (const control of screen.getAllByRole("switch")) expect(control).toHaveAttribute("aria-disabled", "true");
  });

  it("nunca ofrece otorgar la autorización desde el portal", async () => {
    setup({}, meChannels({ has_consent: false }));
    await ready();

    expect(screen.queryByRole("button", { name: /autoriz|otorg|consent/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });
});

describe("ChannelSwitches · accesibilidad", () => {
  it("no tiene violaciones de axe con los canales cargados", async () => {
    const { container } = setup({}, withPush(true));
    await ready();

    expect(await axe(container)).toHaveNoViolations();
  });
});
