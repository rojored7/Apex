// S10-F1 · US-187 (Portal_Inicio.html): «Hola, {nombre}», mi plan y el WOD de hoy con mi resultado, desde GET /me/summary
// (y GET /me/wod-today solo si hay WOD hoy). Estados: carga, error con Reintentar, sin plan y plan por vencer con cómo renovar.
// DESIGN-GAP (S10-D46): el contador de avisos, «nuevo PR», «Clases asistidas», «Racha» y «Próxima clase» no tienen dato en el api.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { axe } from "vitest-axe";
import { apiError, freezeToday, NEQUI_METHODS, plan, renderPortal, type PortalHandlers, SUMMARY_PATH, summary, wod, WOD_TODAY_PATH } from "../../../test/portal";
import PortalHome from "./PortalHome";

const SUMMARY_KEY = `GET ${SUMMARY_PATH}`;
const WOD_KEY = `GET ${WOD_TODAY_PATH}`;

const setup = (handlers: PortalHandlers) => renderPortal(<PortalHome />, { handlers });

beforeEach(() => {
  freezeToday();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("PortalHome · saludo y plan", () => {
  it("saluda por el nombre, nombra el plan, su estado en texto, cuándo vence y cuántos días faltan", async () => {
    setup({ [SUMMARY_KEY]: { status: 200, body: summary() } });

    expect(await screen.findByRole("heading", { level: 1, name: "Hola, Laura" })).toBeInTheDocument();
    const card = screen.getByRole("region", { name: "Mi plan" });
    expect(within(card).getByText("Mensual")).toBeInTheDocument();
    expect(within(card).getByText("Al día")).toBeInTheDocument();
    expect(within(card).getByText("Vence el 28 oct 2026")).toBeInTheDocument();
    expect(within(card).getByText("faltan 8 días")).toBeInTheDocument();
    const progress = within(card).getByRole("progressbar", { name: "Avance de tu plan" });
    expect(progress).toHaveAttribute("aria-valuenow", "73");
  });

  it("con un día o el mismo día lo dice en palabras, y vencido muestra «Venció el»", async () => {
    setup({ [SUMMARY_KEY]: { status: 200, body: summary({ membership: plan({ end_date: "2026-10-21" }) }) } });
    expect(await screen.findByText("falta 1 día")).toBeInTheDocument();
    cleanup();

    setup({ [SUMMARY_KEY]: { status: 200, body: summary({ membership: plan({ end_date: "2026-10-20" }) }) } });
    expect(await screen.findByText("vence hoy")).toBeInTheDocument();
    cleanup();

    setup({ [SUMMARY_KEY]: { status: 200, body: summary({ status: "expired", membership: plan({ status: "expired", end_date: "2026-10-12" }) }) } });
    expect(await screen.findByText("Venció el 12 oct 2026")).toBeInTheDocument();
    expect(screen.getByText("Vencido")).toBeInTheDocument();
  });

  it("un plan por clases muestra cuántas le quedan, con singular", async () => {
    setup({ [SUMMARY_KEY]: { status: 200, body: summary({ membership: plan({ plan_name: "Tiquetera 10", classes_remaining: 6 }) }) } });
    expect(await screen.findByText("Te quedan 6 clases")).toBeInTheDocument();
    cleanup();

    setup({ [SUMMARY_KEY]: { status: 200, body: summary({ membership: plan({ classes_remaining: 1 }) }) } });
    expect(await screen.findByText("Te queda 1 clase")).toBeInTheDocument();
  });

  it("pendiente de pago muestra el saldo", async () => {
    setup({ [SUMMARY_KEY]: { status: 200, body: summary({ status: "pending_payment", balance_cop: 60_000, membership: plan({ status: "pending_payment", paid_cop: 60_000 }) }) } });

    expect(await screen.findByText("Pendiente de pago")).toBeInTheDocument();
    expect(screen.getByText("Saldo: $ 60.000")).toBeInTheDocument();
  });

  it("por vencer o vencido explica cómo renovar con los medios de pago y su pista; al día no", async () => {
    setup({ [SUMMARY_KEY]: { status: 200, body: summary({ status: "expiring", membership: plan({ status: "expiring", end_date: "2026-10-23" }), payment_methods: NEQUI_METHODS }) } });

    const card = await screen.findByRole("region", { name: "Mi plan" });
    expect(within(card).getByText("Para renovar")).toBeInTheDocument();
    expect(within(card).getByText("Nequi")).toBeInTheDocument();
    expect(within(card).getByText("Al 300 000 0000")).toBeInTheDocument();
    expect(within(card).getByText("Efectivo")).toBeInTheDocument();
    cleanup();

    setup({ [SUMMARY_KEY]: { status: 200, body: summary({ payment_methods: [] }) } });
    await screen.findByRole("heading", { level: 1, name: "Hola, Laura" });
    expect(screen.queryByText("Para renovar")).not.toBeInTheDocument();
  });

  it("«Ver mis pagos» lleva a /mi/pagos", async () => {
    setup({ [SUMMARY_KEY]: { status: 200, body: summary() } });

    expect(await screen.findByRole("link", { name: "Ver mis pagos" })).toHaveAttribute("href", "/mi/pagos");
  });

  it("sin plan vigente pinta el estado vacío «Sin plan vigente» con qué hacer", async () => {
    setup({ [SUMMARY_KEY]: { status: 200, body: summary({ status: "none", membership: null, last_payment: null }) } });

    expect(await screen.findByText("Sin plan vigente")).toBeInTheDocument();
    expect(screen.getByText(/Acércate al box/)).toBeInTheDocument();
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  });

  it("sin plan vigente pero con uno futuro lo muestra como «Tu próximo plan»", async () => {
    setup({ [SUMMARY_KEY]: { status: 200, body: summary({ status: "none", membership: null, future_membership: plan({ plan_name: "Trimestral", status: "active", start_date: "2026-11-01", end_date: "2027-01-30" }) }) } });

    expect(await screen.findByText("Tu próximo plan")).toBeInTheDocument();
    expect(screen.getByText("Trimestral")).toBeInTheDocument();
    expect(screen.getByText("Empieza el 1 nov 2026")).toBeInTheDocument();
  });
});

describe("PortalHome · WOD de hoy", () => {
  const withWod = { wod_today: { title: "Helen", score_type: "time" } } as const;

  it("muestra el WOD de hoy con su descripción y mi resultado con el nivel y su estado", async () => {
    setup({
      [SUMMARY_KEY]: { status: 200, body: summary({ ...withWod, my_result: { level: "rx", seconds: 702, rounds: null, reps: null, load_g: null, capped: false, status: "pending" } }) },
      [WOD_KEY]: { status: 200, body: wod() },
    });

    const card = await screen.findByRole("region", { name: "WOD de hoy" });
    expect(await within(card).findByText("3 rondas por tiempo: run 400 m, 21 KB swing, 12 pull-up")).toBeInTheDocument();
    expect(within(card).getByRole("heading", { level: 2, name: "Helen" })).toBeInTheDocument();
    expect(within(card).getByText("Mi resultado")).toBeInTheDocument();
    expect(within(card).getByText("11:42 · RX")).toBeInTheDocument();
    expect(within(card).getByText("Por validar")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: /Ver mis WODs/ })).toHaveAttribute("href", "/mi/wods");
  });

  it("un resultado validado y uno descartado se dicen en palabras", async () => {
    setup({
      [SUMMARY_KEY]: { status: 200, body: summary({ ...withWod, my_result: { level: "scaled", seconds: 800, rounds: null, reps: null, load_g: null, capped: false, status: "validated" } }) },
      [WOD_KEY]: { status: 200, body: wod() },
    });
    expect(await screen.findByText("Validado")).toBeInTheDocument();
    expect(screen.getByText("13:20 · Escalado")).toBeInTheDocument();
    cleanup();

    setup({
      [SUMMARY_KEY]: { status: 200, body: summary({ ...withWod, my_result: { level: "rx", seconds: 800, rounds: null, reps: null, load_g: null, capped: false, status: "voided" } }) },
      [WOD_KEY]: { status: 200, body: wod() },
    });
    expect(await screen.findByText("Descartado")).toBeInTheDocument();
  });

  it("hay WOD pero aún no registra resultado", async () => {
    setup({ [SUMMARY_KEY]: { status: 200, body: summary(withWod) }, [WOD_KEY]: { status: 200, body: wod() } });

    expect(await screen.findByText("Aún no registras tu resultado de hoy.")).toBeInTheDocument();
  });

  it("si la descripción no carga el WOD se ve igual con su título y un aviso", async () => {
    setup({ [SUMMARY_KEY]: { status: 200, body: summary(withWod) }, [WOD_KEY]: apiError(500, "internal_error") });

    expect(await screen.findByRole("heading", { level: 2, name: "Helen" })).toBeInTheDocument();
    expect(await screen.findByText("No pudimos cargar el detalle del WOD.")).toBeInTheDocument();
  });

  it("sin WOD hoy no pide el detalle y lo dice", async () => {
    const { mock } = setup({ [SUMMARY_KEY]: { status: 200, body: summary() } });

    expect(await screen.findByText("Hoy no hay WOD publicado.")).toBeInTheDocument();
    expect(mock.callsTo(WOD_KEY)).toHaveLength(0);
  });
});

describe("PortalHome · estados", () => {
  it("cargando anuncia «Cargando tu inicio…» y marca la región como ocupada", async () => {
    setup({ [SUMMARY_KEY]: () => new Promise(() => undefined) });

    expect(await screen.findByRole("status")).toHaveTextContent("Cargando tu inicio…");
    expect(document.querySelector("[aria-busy='true']")).not.toBeNull();
  });

  it("un error muestra qué pasó y Reintentar vuelve a pedir el resumen", async () => {
    let calls = 0;
    const { mock, user } = setup({
      [SUMMARY_KEY]: () => {
        calls += 1;
        return calls === 1 ? apiError(500, "internal_error") : { status: 200, body: summary() };
      },
    });

    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cargar tu inicio. Intenta de nuevo en un momento.");
    await user.click(screen.getByRole("button", { name: "Reintentar" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Hola, Laura" })).toBeInTheDocument();
    expect(mock.callsTo(SUMMARY_KEY)).toHaveLength(2);
  });

  it("un 429 dice cuánto esperar y un 403 que la cuenta no es de socio", async () => {
    setup({ [SUMMARY_KEY]: apiError(429, "rate_limited", { "Retry-After": "30" }) });
    expect(await screen.findByRole("alert")).toHaveTextContent("Hiciste muchas consultas seguidas. Espera 30 segundos e intenta de nuevo.");
    cleanup();

    setup({ [SUMMARY_KEY]: apiError(403, "forbidden") });
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Esta cuenta no tiene un perfil de socio.");
    });
    expect(screen.queryByRole("button", { name: "Reintentar" })).not.toBeInTheDocument();
  });

  it("no tiene violaciones de axe con el plan y el WOD", async () => {
    const { container } = setup({
      [SUMMARY_KEY]: { status: 200, body: summary({ wod_today: { title: "Helen", score_type: "time" }, my_result: { level: "rx", seconds: 702, rounds: null, reps: null, load_g: null, capped: false, status: "validated" } }) },
      [WOD_KEY]: { status: 200, body: wod() },
    });
    await screen.findByText("3 rondas por tiempo: run 400 m, 21 KB swing, 12 pull-up");

    expect(await axe(container)).toHaveNoViolations();
  });
});
