// S10-F1 · US-188 (Portal_Pagos.html): GET /me/payments con chips de año (?year=), «Cargar más» y «Recibo» (PDF por api.blob);
// «Membresía actual», pagado y saldo salen de GET /me/summary.
// - El pago anulado se muestra con la etiqueta «Anulado», SIN motivo y SIN botón «Recibo» (S10-D13, PREGUNTA 1 del blueprint).
// - Estados: carga, vacío «Aún no tienes pagos», error con Reintentar y error de la descarga junto a su fila.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { axe } from "vitest-axe";
import { apiError, freezeToday, payment, PAYMENTS_PATH, paymentId, plan, receiptPath, renderPortal, sliceReply, type PortalHandlers, SUMMARY_PATH, summary } from "../../../test/portal";
import PortalPayments from "./PortalPayments";

const saved = vi.hoisted(() => ({ calls: [] as { filename: string | null; text: string; fallback: string }[] }));

vi.mock("../../../shared/lib/download", () => ({
  saveDownload: vi.fn(async (result: { blob: Blob; filename: string | null }, fallback: string) => {
    saved.calls.push({ filename: result.filename, text: await result.blob.text(), fallback });
  }),
}));

const SUMMARY_KEY = `GET ${SUMMARY_PATH}`;
const PAYMENTS_KEY = `GET ${PAYMENTS_PATH}`;
const PDF = { status: 200, file: { content: "%PDF-1.4", contentType: "application/pdf", filename: "recibo-a0a0a0a0.pdf" } } as const;

const rows = [
  payment(1, { amount_cop: 120_000, paid_at: "2026-10-02T15:00:00Z", method: "nequi", plan_name: "Mensual" }),
  payment(2, { amount_cop: 120_000, paid_at: "2026-09-01T15:00:00Z", method: "cash", plan_name: "Mensual" }),
  payment(3, { amount_cop: 60_000, paid_at: "2026-08-15T15:00:00Z", method: "breb", plan_name: "Mensual" }),
];

function setup(options: { route?: string; payments?: readonly unknown[]; extra?: PortalHandlers } = {}) {
  const { route = "/mi/pagos", payments = rows, extra = {} } = options;
  return renderPortal(<PortalPayments />, {
    route,
    handlers: { [SUMMARY_KEY]: { status: 200, body: summary() }, [PAYMENTS_KEY]: (call) => sliceReply(call, payments), ...extra },
  });
}

beforeEach(() => {
  freezeToday();
  saved.calls.length = 0;
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("PortalPayments · membresía actual y lista", () => {
  it("«Membresía actual» muestra el plan, su rango, lo pagado y el saldo desde el resumen", async () => {
    setup();

    expect(await screen.findByRole("heading", { level: 1, name: "Mis pagos" })).toBeInTheDocument();
    const box = await screen.findByRole("region", { name: "Membresía actual" });
    expect(within(box).getByText("Mensual")).toBeInTheDocument();
    expect(within(box).getByText("29 sept–28 oct")).toBeInTheDocument();
    expect(within(box).getByText("Pagado: $ 120.000")).toBeInTheDocument();
    expect(within(box).getByText("Saldo: $ 0")).toBeInTheDocument();
  });

  it("con saldo pendiente lo muestra, y sin membresía lo dice", async () => {
    setup({ extra: { [SUMMARY_KEY]: { status: 200, body: summary({ status: "pending_payment", balance_cop: 60_000, membership: plan({ status: "pending_payment", paid_cop: 60_000 }) }) } } });
    const box = await screen.findByRole("region", { name: "Membresía actual" });
    expect(await within(box).findByText("Saldo: $ 60.000")).toBeInTheDocument();
    cleanup();

    setup({ extra: { [SUMMARY_KEY]: { status: 200, body: summary({ status: "none", membership: null }) } } });
    expect(await screen.findByText("No tienes una membresía vigente.")).toBeInTheDocument();
  });

  it("lista cada pago con monto, fecha, medio y plan, y un botón «Recibo» con nombre completo", async () => {
    setup();

    const list = await screen.findByRole("list", { name: "Pagos" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(within(items[0] as HTMLElement).getByText("$ 120.000")).toBeInTheDocument();
    expect(within(items[0] as HTMLElement).getByText("2 oct 2026 · Nequi · Mensual")).toBeInTheDocument();
    expect(within(items[1] as HTMLElement).getByText("1 sept 2026 · Efectivo · Mensual")).toBeInTheDocument();
    expect(within(items[2] as HTMLElement).getByText("15 ago 2026 · Bre-B · Mensual")).toBeInTheDocument();
    expect(within(items[0] as HTMLElement).getByRole("button", { name: "Descargar el recibo del pago del 2 oct 2026 por $ 120.000" })).toHaveTextContent("Recibo");
  });

  it("agrega la referencia cuando el pago la trae", async () => {
    setup({ payments: [payment(1, { reference: "REF-889" })] });

    expect(await screen.findByText("Ref. REF-889")).toBeInTheDocument();
  });
});

describe("PortalPayments · pago anulado", () => {
  const voided = payment(9, { voided: true, amount_cop: 90_000, paid_at: "2026-07-10T15:00:00Z", method: "cash" });

  it("lo pinta con la etiqueta «Anulado», sin botón «Recibo» y sin ningún motivo", async () => {
    setup({ payments: [rows[0], voided] });

    const item = (await screen.findAllByRole("listitem"))[1] as HTMLElement;
    expect(within(item).getByText("Anulado")).toBeInTheDocument();
    expect(within(item).getByText("$ 90.000")).toBeInTheDocument();
    expect(within(item).queryByRole("button", { name: /recibo/i })).not.toBeInTheDocument();
    expect(item).not.toHaveTextContent(/motivo|void_reason/i);
    // El otro pago sí tiene recibo.
    expect(screen.getAllByRole("button", { name: /Descargar el recibo/ })).toHaveLength(1);
  });

  it("explica en la nota al pie que los anulados se ven como «Anulado»", async () => {
    setup({ payments: [voided] });

    expect(await screen.findByText(/Los pagos anulados aparecen con la etiqueta «Anulado»/)).toBeInTheDocument();
  });
});

describe("PortalPayments · chips de año", () => {
  it("por defecto el año actual, con el anterior y «Todos»; la primera petición lleva ese año", async () => {
    const { mock } = setup();

    const group = await screen.findByRole("group", { name: "Año" });
    expect(within(group).getByRole("button", { name: "2026" })).toHaveAttribute("aria-pressed", "true");
    expect(within(group).getByRole("button", { name: "2025" })).toHaveAttribute("aria-pressed", "false");
    expect(within(group).getByRole("button", { name: "Todos" })).toHaveAttribute("aria-pressed", "false");
    await screen.findByRole("list", { name: "Pagos" });
    const first = new URL(mock.callsTo(PAYMENTS_KEY)[0]?.url ?? "", "http://apex.test");
    expect(first.searchParams.get("year")).toBe("2026");
    expect(first.searchParams.get("limit")).toBe("25");
    expect(first.searchParams.get("offset")).toBe("0");
  });

  it("elegir 2025 pide ese año desde el principio y lo deja en la URL (?year=2025)", async () => {
    const { mock, user } = setup();
    await screen.findByRole("list", { name: "Pagos" });

    await user.click(screen.getByRole("button", { name: "2025" }));

    await waitFor(() => {
      expect(screen.getByTestId("where")).toHaveTextContent("/mi/pagos?year=2025");
    });
    await waitFor(() => {
      expect(mock.callsTo(PAYMENTS_KEY).some((c) => new URL(c.url, "http://apex.test").searchParams.get("year") === "2025")).toBe(true);
    });
    expect(screen.getByRole("button", { name: "2025" })).toHaveAttribute("aria-pressed", "true");
  });

  it("«Todos» pide sin año y vuelve a pintar ?year=todos", async () => {
    const { mock, user } = setup();
    await screen.findByRole("list", { name: "Pagos" });

    await user.click(screen.getByRole("button", { name: "Todos" }));

    await waitFor(() => {
      expect(screen.getByTestId("where")).toHaveTextContent("/mi/pagos?year=todos");
    });
    await waitFor(() => {
      expect(mock.callsTo(PAYMENTS_KEY).some((c) => !new URL(c.url, "http://apex.test").searchParams.has("year"))).toBe(true);
    });
  });

  it("entra con ?year=2025 ya elegido y un año inválido cae al actual", async () => {
    setup({ route: "/mi/pagos?year=2025" });
    expect(await screen.findByRole("button", { name: "2025" })).toHaveAttribute("aria-pressed", "true");
    cleanup();

    setup({ route: "/mi/pagos?year=abc" });
    expect(await screen.findByRole("button", { name: "2026" })).toHaveAttribute("aria-pressed", "true");
    cleanup();

    setup({ route: "/mi/pagos?year=1999" });
    expect(await screen.findByRole("button", { name: "2026" })).toHaveAttribute("aria-pressed", "true");
  });

  it("volver a tocar el chip activo no lo apaga", async () => {
    const { user } = setup();
    await screen.findByRole("list", { name: "Pagos" });

    await user.click(screen.getByRole("button", { name: "2026" }));

    expect(screen.getByRole("button", { name: "2026" })).toHaveAttribute("aria-pressed", "true");
  });
});

describe("PortalPayments · cargar más", () => {
  const many = Array.from({ length: 30 }, (_, i) => payment(i + 1, { amount_cop: 10_000 + i * 1_000 }));

  it("con 30 pagos pinta 25 y «Cargar más» trae los otros 5 con offset 25 sin perder los primeros", async () => {
    const { mock, user } = setup({ payments: many });
    expect(await within(await screen.findByRole("list", { name: "Pagos" })).findAllByRole("listitem")).toHaveLength(25);

    await user.click(screen.getByRole("button", { name: "Cargar más" }));

    await waitFor(() => {
      expect(within(screen.getByRole("list", { name: "Pagos" })).getAllByRole("listitem")).toHaveLength(30);
    });
    expect(new URL(mock.callsTo(PAYMENTS_KEY)[1]?.url ?? "", "http://apex.test").searchParams.get("offset")).toBe("25");
    expect(screen.queryByRole("button", { name: "Cargar más" })).not.toBeInTheDocument();
  });

  it("si cargar más falla avisa junto al botón y conserva lo ya cargado", async () => {
    let calls = 0;
    const { user } = setup({
      payments: many,
      extra: {
        [PAYMENTS_KEY]: (call) => {
          calls += 1;
          return calls === 1 ? sliceReply(call, many) : apiError(500, "internal_error");
        },
      },
    });
    await screen.findByRole("list", { name: "Pagos" });

    await user.click(screen.getByRole("button", { name: "Cargar más" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cargar más pagos. Intenta de nuevo.");
    expect(within(screen.getByRole("list", { name: "Pagos" })).getAllByRole("listitem")).toHaveLength(25);
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
  });
});

describe("PortalPayments · recibo", () => {
  it("descarga el PDF del pago propio con api.blob y lo entrega al navegador", async () => {
    const { mock, user } = setup({ extra: { [`GET ${receiptPath(paymentId(1))}`]: PDF } });
    const button = await screen.findByRole("button", { name: "Descargar el recibo del pago del 2 oct 2026 por $ 120.000" });

    await user.click(button);

    await waitFor(() => {
      expect(saved.calls).toHaveLength(1);
    });
    expect(saved.calls[0]).toMatchObject({ text: "%PDF-1.4", fallback: `recibo-${paymentId(1).slice(0, 8)}.pdf` });
    expect(mock.callsTo(`GET ${receiptPath(paymentId(1))}`)).toHaveLength(1);
  });

  it("un 404 explica que el pago ya no existe, junto a su fila", async () => {
    const { user } = setup({ extra: { [`GET ${receiptPath(paymentId(1))}`]: apiError(404, "payment_not_found") } });
    await user.click(await screen.findByRole("button", { name: /Descargar el recibo del pago del 2 oct 2026/ }));

    const item = (await screen.findAllByRole("listitem"))[0] as HTMLElement;
    expect(await within(item).findByRole("alert")).toHaveTextContent("No encontramos este pago. Actualiza la lista e intenta de nuevo.");
  });

  it("un 429 dice cuánto esperar", async () => {
    const { user } = setup({ extra: { [`GET ${receiptPath(paymentId(1))}`]: apiError(429, "rate_limited", { "Retry-After": "20" }) } });
    await user.click(await screen.findByRole("button", { name: /Descargar el recibo del pago del 2 oct 2026/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Hiciste muchas descargas seguidas. Espera 20 segundos e intenta de nuevo.");
  });
});

describe("PortalPayments · estados", () => {
  it("sin pagos pinta «Aún no tienes pagos» y, con año elegido, sugiere «Todos»", async () => {
    setup({ payments: [] });

    expect(await screen.findByText("Aún no tienes pagos")).toBeInTheDocument();
    expect(screen.getByText(/en 2026/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cargar más" })).not.toBeInTheDocument();
  });

  it("cargando anuncia «Cargando tus pagos…» y marca la lista como ocupada", async () => {
    setup({ extra: { [PAYMENTS_KEY]: () => new Promise(() => undefined) } });

    expect(await screen.findByText("Cargando tus pagos…")).toBeInTheDocument();
    expect(document.querySelector("[aria-busy='true']")).not.toBeNull();
  });

  it("un error de la lista muestra qué pasó y Reintentar vuelve a pedirla", async () => {
    let calls = 0;
    const { mock, user } = setup({
      extra: {
        [PAYMENTS_KEY]: (call) => {
          calls += 1;
          return calls === 1 ? apiError(500, "internal_error") : sliceReply(call, rows);
        },
      },
    });

    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cargar tus pagos. Intenta de nuevo en un momento.");
    await user.click(screen.getByRole("button", { name: "Reintentar" }));

    expect(await screen.findByRole("list", { name: "Pagos" })).toBeInTheDocument();
    expect(mock.callsTo(PAYMENTS_KEY)).toHaveLength(2);
  });

  it("si el resumen falla, la lista sigue y el cuadro de la membresía avisa con su propio Reintentar", async () => {
    setup({ extra: { [SUMMARY_KEY]: apiError(500, "internal_error") } });

    expect(await screen.findByRole("list", { name: "Pagos" })).toBeInTheDocument();
    expect(await screen.findByText("No pudimos cargar tu membresía. Intenta de nuevo en un momento.")).toBeInTheDocument();
  });

  it("no tiene violaciones de axe con la lista, un anulado y los chips", async () => {
    const { container } = setup({ payments: [rows[0], payment(9, { voided: true })] });
    await screen.findByRole("list", { name: "Pagos" });
    await screen.findByRole("region", { name: "Membresía actual" });

    expect(await axe(container)).toHaveNoViolations();
  });

  it("un año más viejo en la URL aparece como un chip más y queda elegido", async () => {
    setup({ route: "/mi/pagos?year=2024" });

    const chip = await screen.findByRole("button", { name: "2024" });
    expect(chip).toHaveAttribute("aria-pressed", "true");
    expect(screen.getAllByRole("button", { name: /^(2026|2025|2024|Todos)$/ }).map((button) => button.textContent)).toEqual(["2026", "2025", "2024", "Todos"]);
  });

  it("volver al año actual desde otro año quita `?year=` de la URL", async () => {
    const { user } = setup({ route: "/mi/pagos?year=2025" });
    await screen.findByRole("list", { name: "Pagos" });

    await user.click(screen.getByRole("button", { name: "2026" }));

    await waitFor(() => {
      expect(screen.getByTestId("where").textContent).toBe("/mi/pagos");
    });
  });

  it("sin pagos y con «Todos» dice que aparecerán cuando pague una membresía", async () => {
    setup({ route: "/mi/pagos?year=todos", payments: [] });

    expect(await screen.findByText("Cuando pagues una membresía, aparecerá aquí.")).toBeInTheDocument();
  });

  it("el Reintentar del cuadro de la membresía vuelve a pedir el resumen", async () => {
    let calls = 0;
    const { user } = setup({
      extra: {
        [SUMMARY_KEY]: () => {
          calls += 1;
          return calls === 1 ? apiError(500, "internal_error") : { status: 200, body: summary() };
        },
      },
    });
    const box = await screen.findByRole("region", { name: "Membresía actual" });

    await user.click(await within(box).findByRole("button", { name: "Reintentar" }));

    expect(await within(box).findByText("Pagado: $ 120.000")).toBeInTheDocument();
  });
});
