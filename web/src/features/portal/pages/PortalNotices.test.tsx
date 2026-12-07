// S10-F5 · US-193, US-194 (Portal_Avisos.html): «Mis avisos» junta tres partes: las notificaciones de este celular, por dónde quiero que me
// avisen y los avisos recibidos (GET /me/notifications con «Cargar más»). La autorización de datos solo se ve en «Yo».
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { axe } from "vitest-axe";
import {
  apiError,
  CHANNELS_PATH,
  freezeToday,
  meChannels,
  meNotice,
  NOTICES_PATH,
  renderPortal,
  sliceReply,
  type PortalHandlers,
} from "../../../test/portal";
import { installPushBrowser, type PushBrowser } from "../../../test/pushBrowser";
import PortalNotices from "./PortalNotices";

const NOTICES_KEY = `GET ${NOTICES_PATH}`;
const CHANNELS_KEY = `GET ${CHANNELS_PATH}`;

let browser: PushBrowser;

function setup(options: { notices?: readonly unknown[]; extra?: PortalHandlers } = {}) {
  const { notices = [meNotice(1)], extra = {} } = options;
  browser = installPushBrowser();
  return renderPortal(<PortalNotices />, {
    route: "/mi/avisos",
    handlers: {
      [CHANNELS_KEY]: { status: 200, body: meChannels() },
      [NOTICES_KEY]: (call) => sliceReply(call, notices),
      ...extra,
    },
  });
}

beforeEach(() => {
  freezeToday();
});

afterEach(() => {
  cleanup();
  browser.restore();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("PortalNotices · la pantalla", () => {
  it("tiene el título «Mis avisos», vuelve a «Yo» y junta las tres partes", async () => {
    setup();

    expect(await screen.findByRole("heading", { level: 1, name: "Mis avisos" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Volver a Yo" })).toHaveAttribute("href", "/mi/datos");
    expect(await screen.findByRole("region", { name: "Notificaciones en este celular" })).toBeInTheDocument();
    expect(await screen.findByRole("group", { name: "Por dónde quiero que me avisen" })).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Recibidos" })).toBeInTheDocument();
  });

  it("no ofrece Telegram: el socio solo recibe por push, correo y WhatsApp del box", async () => {
    setup();
    await screen.findByRole("group", { name: "Por dónde quiero que me avisen" });

    expect(screen.queryByRole("switch", { name: /Telegram/ })).not.toBeInTheDocument();
    expect(screen.getAllByRole("switch")).toHaveLength(3);
  });
});

describe("PortalNotices · recibidos", () => {
  it("cada aviso dice su texto y, debajo, cuándo y por qué canal", async () => {
    setup({
      notices: [
        meNotice(1, { sent_at: "2026-10-20T12:00:00Z", channel: "push" }),
        meNotice(2, { sent_at: "2026-10-02T15:00:00Z", channel: "email", body: "Recibo de tu pago de $120.000 (Nequi)." }),
        meNotice(3, { sent_at: null, channel: "whatsapp_link", target_date: "2026-09-25", body: "Tu plan Mensual vence el 28 de septiembre." }),
      ],
    });

    const list = await screen.findByRole("list", { name: "Recibidos" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("Tu plan Mensual vence el 28 de octubre. (1)");
    expect(items[0]).toHaveTextContent("hoy, 7:00 a. m. · push");
    expect(items[1]).toHaveTextContent("Recibo de tu pago de $120.000 (Nequi).");
    expect(items[1]).toHaveTextContent("2 oct 2026, 10:00 a. m. · correo");
    expect(items[2]).toHaveTextContent("25 sept 2026 · WhatsApp");
  });

  it("mientras carga anuncia «Cargando tus avisos…»", () => {
    setup();

    expect(screen.getAllByRole("status").map((node) => node.textContent)).toContain("Cargando tus avisos…");
  });

  it("sin avisos dice que aún no tiene y cuándo los verá", async () => {
    setup({ notices: [] });

    expect(await screen.findByText("Aún no tienes avisos")).toBeInTheDocument();
    expect(screen.getByText("Cuando el box te envíe un aviso, lo verás aquí.")).toBeInTheDocument();
  });

  it("con 30 avisos pinta 25 y «Cargar más» trae los otros 5 con offset 25", async () => {
    const notices = Array.from({ length: 30 }, (_, i) => meNotice(i + 1));
    const { user, mock } = setup({ notices });
    const list = await screen.findByRole("list", { name: "Recibidos" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(25);

    await user.click(screen.getByRole("button", { name: "Cargar más" }));

    await waitFor(() => {
      expect(within(screen.getByRole("list", { name: "Recibidos" })).getAllByRole("listitem")).toHaveLength(30);
    });
    expect(mock.callsTo(NOTICES_KEY).map((call) => new URL(call.url, "http://apex.test").searchParams.get("offset"))).toEqual(["0", "25"]);
    expect(screen.queryByRole("button", { name: "Cargar más" })).not.toBeInTheDocument();
  });

  it("si cargar más falla lo dice junto al botón y conserva lo ya cargado", async () => {
    let calls = 0;
    const notices = Array.from({ length: 30 }, (_, i) => meNotice(i + 1));
    const { user } = setup({
      extra: {
        [NOTICES_KEY]: (call) => {
          calls += 1;
          return calls === 1 ? sliceReply(call, notices) : apiError(500, "internal_error");
        },
      },
    });
    await screen.findByRole("list", { name: "Recibidos" });

    await user.click(screen.getByRole("button", { name: "Cargar más" }));

    expect(await screen.findByText("No pudimos cargar más avisos. Intenta de nuevo.")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Recibidos" })).getAllByRole("listitem")).toHaveLength(25);
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
  });

  it("un error de la lista dice qué pasó y Reintentar vuelve a pedirla", async () => {
    let calls = 0;
    const { user } = setup({
      extra: {
        [NOTICES_KEY]: (call) => {
          calls += 1;
          return calls === 1 ? apiError(500, "internal_error") : sliceReply(call, [meNotice(1)]);
        },
      },
    });

    const alert = await screen.findByText("No pudimos cargar tus avisos. Intenta de nuevo en un momento.");
    expect(alert).toBeInTheDocument();
    await user.click(within(alert.closest("[role='alert']") as HTMLElement).getByRole("button", { name: "Reintentar" }));

    expect(await screen.findByRole("list", { name: "Recibidos" })).toBeInTheDocument();
  });

  it("un 403 dice que la cuenta no es de un socio y no ofrece Reintentar en la lista", async () => {
    setup({ extra: { [NOTICES_KEY]: apiError(403, "forbidden") } });

    const text = await screen.findAllByText("Esta cuenta no tiene un perfil de socio.");
    const box = text[0]?.closest("[role='alert']") as HTMLElement;
    expect(within(box).queryByRole("button", { name: "Reintentar" })).not.toBeInTheDocument();
  });
});

describe("PortalNotices · accesibilidad", () => {
  it("no tiene violaciones de axe con la pantalla completa", async () => {
    const { container } = setup({ notices: [meNotice(1), meNotice(2, { channel: "email" })] });
    await screen.findByRole("list", { name: "Recibidos" });
    await screen.findByRole("group", { name: "Por dónde quiero que me avisen" });
    await waitFor(() => {
      expect(screen.getByTestId("push-state")).toBeInTheDocument();
    });

    expect(await axe(container)).toHaveNoViolations();
  });
});
