// S10-F2 · US-189 (Portal_WODs.html): «WODs» del socio. GET /me/wod-today (el WOD de hoy y su formulario de marca por `score_type`),
// GET /me/results (mi historial con «Cargar más») y GET /me/benchmarks/{id} («Tu mejor Helen»). POST /me/results envía la marca.
// - Estados del resultado: «Por validar», «Validado» y «Descartado» con el texto del motivo (lista cerrada, M-5, S10-D34).
// - Con un resultado vigente de hoy no hay formulario (el api daría 409); tras un descarte se puede enviar otro.
// - «No terminé» solo con time cap. Carga, vacío, error con Reintentar y accesibilidad.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { axe } from "vitest-axe";
import { apiError, BENCHMARK_ID, benchmarkPath, benchmarkSeries, freezeToday, meResult, renderPortal, RESULTS_PATH, sliceReply, WOD_ID, WOD_TODAY_PATH, wod, type PortalHandlers } from "../../../test/portal";
import PortalWods from "./PortalWods";

const WOD_KEY = `GET ${WOD_TODAY_PATH}`;
const RESULTS_KEY = `GET ${RESULTS_PATH}`;
const SUBMIT_KEY = `POST ${RESULTS_PATH}`;
const BENCHMARK_KEY = `GET ${benchmarkPath(BENCHMARK_ID)}`;

function setup(options: { wod?: unknown; results?: readonly unknown[]; extra?: PortalHandlers } = {}) {
  const { wod: today = wod(), results = [], extra = {} } = options;
  return renderPortal(<PortalWods />, {
    route: "/mi/wods",
    handlers: {
      [WOD_KEY]: { status: 200, body: today },
      [RESULTS_KEY]: (call) => sliceReply(call, results),
      [BENCHMARK_KEY]: { status: 200, body: benchmarkSeries({ attempts: [] }) },
      ...extra,
    },
  });
}

beforeEach(() => {
  freezeToday();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("PortalWods · el WOD de hoy", () => {
  it("muestra el WOD con su tipo de marca, su descripción y el formulario con «Enviar»", async () => {
    setup({ wod: wod({ time_cap_s: 1200 }) });

    expect(await screen.findByRole("heading", { level: 1, name: "WODs" })).toBeInTheDocument();
    const card = await screen.findByRole("region", { name: "WOD de hoy" });
    expect(within(card).getByRole("heading", { level: 2, name: "Helen" })).toBeInTheDocument();
    expect(within(card).getByText("3 rondas por tiempo: run 400 m, 21 KB swing, 12 pull-up")).toBeInTheDocument();
    expect(within(card).getByText("Por tiempo")).toBeInTheDocument();
    expect(within(card).getByText("Límite 20:00")).toBeInTheDocument();
    expect(await within(card).findByRole("form", { name: "Registrar mi resultado" })).toBeInTheDocument();
    expect(within(card).getByText("Registrar mi resultado (el coach lo valida)")).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Enviar" })).toBeInTheDocument();
  });

  it("muestra cargando con un estado anunciado mientras llegan los datos", () => {
    setup();

    expect(screen.getByRole("status")).toHaveTextContent("Cargando tus WODs…");
  });

  it.each([
    ["time", ["Tiempo (mm:ss)"], ["Rondas", "Repeticiones", "Carga (kg)"]],
    ["rounds_reps", ["Rondas", "Repeticiones"], ["Tiempo (mm:ss)", "Carga (kg)"]],
    ["reps", ["Repeticiones"], ["Tiempo (mm:ss)", "Rondas", "Carga (kg)"]],
    ["load", ["Carga (kg)"], ["Tiempo (mm:ss)", "Rondas", "Repeticiones"]],
  ])("un WOD de tipo %s pide solo los campos de su marca", async (scoreType, present, absent) => {
    setup({ wod: wod({ score_type: scoreType }) });

    await screen.findByRole("form", { name: "Registrar mi resultado" });
    for (const label of present) expect(screen.getByLabelText(label)).toBeInTheDocument();
    for (const label of absent) expect(screen.queryByLabelText(label)).not.toBeInTheDocument();
    expect(screen.getByRole("radiogroup", { name: "Nivel" })).toBeInTheDocument();
  });

  it("«No terminé» solo aparece cuando el WOD tiene un límite de tiempo", async () => {
    setup({ wod: wod({ time_cap_s: 1200 }) });
    expect(await screen.findByRole("button", { name: "No terminé" })).toBeInTheDocument();
    cleanup();

    setup({ wod: wod({ time_cap_s: null }) });
    await screen.findByRole("form", { name: "Registrar mi resultado" });
    expect(screen.queryByRole("button", { name: /No termin/ })).not.toBeInTheDocument();
  });

  it("un WOD sin marca no pide resultado y lo dice", async () => {
    setup({ wod: wod({ score_type: "none" }) });

    expect(await screen.findByText("Este WOD no registra resultados.")).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Registrar mi resultado" })).not.toBeInTheDocument();
  });

  it("sin WOD hoy dice «Hoy no hay WOD publicado.» y el historial sigue", async () => {
    setup({ wod: null, results: [meResult(1, { wod_title: "Grace", wod_date: "2026-10-14", status: "validated" })] });

    expect(await screen.findByText("Hoy no hay WOD publicado.")).toBeInTheDocument();
    expect(await screen.findByText("Grace")).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Registrar mi resultado" })).not.toBeInTheDocument();
  });

  it("«Tu mejor Helen» sale del mejor intento del benchmark; sin intentos no se dibuja", async () => {
    setup({ extra: { [BENCHMARK_KEY]: { status: 200, body: benchmarkSeries() } } });

    expect(await screen.findByText("Tu mejor Helen: 12:10 RX (12 mar 2026)")).toBeInTheDocument();
    cleanup();

    setup();
    await screen.findByRole("form", { name: "Registrar mi resultado" });
    await waitFor(() => {
      expect(screen.queryByText(/Tu mejor/)).not.toBeInTheDocument();
    });
  });
});

describe("PortalWods · estados del resultado de hoy", () => {
  it("«Por validar»: muestra mi marca, el estado y no ofrece enviar otra", async () => {
    setup({ results: [meResult(1, { status: "pending" })] });

    const card = await screen.findByRole("region", { name: "WOD de hoy" });
    expect(await within(card).findByText("Mi resultado")).toBeInTheDocument();
    expect(within(card).getByText("11:42 · RX")).toBeInTheDocument();
    expect(within(card).getByText("Por validar")).toBeInTheDocument();
    expect(within(card).queryByRole("form", { name: "Registrar mi resultado" })).not.toBeInTheDocument();
  });

  it("«Validado»: muestra el estado sin formulario", async () => {
    setup({ results: [meResult(1, { status: "validated" })] });

    const card = await screen.findByRole("region", { name: "WOD de hoy" });
    expect(await within(card).findByText("Validado")).toBeInTheDocument();
    expect(within(card).queryByRole("form", { name: "Registrar mi resultado" })).not.toBeInTheDocument();
  });

  it.each([
    ["marca_incorrecta", "La marca no coincide con la que anotó el coach."],
    ["no_asistio", "No aparece que hayas asistido a esa clase."],
    ["duplicado", "Ya existía un resultado tuyo de este WOD."],
    ["otro", "El box lo descartó por otro motivo. Pregunta en recepción."],
  ] as const)("«Descartado» por %s muestra su motivo en palabras y deja enviar otro", async (reason, text) => {
    setup({ results: [meResult(1, { status: "rejected", reject_reason: reason })] });

    const card = await screen.findByRole("region", { name: "WOD de hoy" });
    expect(await within(card).findByText("Descartado")).toBeInTheDocument();
    expect(within(card).getByText(text)).toBeInTheDocument();
    expect(within(card).getByRole("form", { name: "Registrar mi resultado" })).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Enviar" })).toBeEnabled();
  });

  it("tras un descarte el socio envía otro y el nuevo queda «Por validar»", async () => {
    let rows = [meResult(1, { status: "rejected", reject_reason: "marca_incorrecta" })];
    const { user, mock } = setup({
      extra: {
        [RESULTS_KEY]: (call) => sliceReply(call, rows),
        [SUBMIT_KEY]: () => {
          rows = [meResult(2, { status: "pending", seconds: 690 })];
          return { status: 201, body: rows[0] };
        },
      },
    });

    await user.type(await screen.findByLabelText("Tiempo (mm:ss)"), "11:30");
    await user.click(screen.getByRole("button", { name: "Enviar" }));

    const card = screen.getByRole("region", { name: "WOD de hoy" });
    expect(await within(card).findByText("Por validar")).toBeInTheDocument();
    expect(within(card).queryByText("Descartado")).not.toBeInTheDocument();
    expect(within(card).queryByRole("form", { name: "Registrar mi resultado" })).not.toBeInTheDocument();
    expect(mock.callsTo(SUBMIT_KEY)[0]?.body).toEqual({ wod_id: WOD_ID, level: "rx", seconds: 690, rounds: null, reps: null, load_g: null, capped: false, scaled_movement_ids: [] });
  });

  it("si no cargan mis resultados no ofrece el formulario (daría 409) y deja reintentar", async () => {
    const { user } = setup({ extra: { [RESULTS_KEY]: apiError(500, "internal_error") } });

    expect(await screen.findByText("No pudimos cargar tus resultados. Intenta de nuevo en un momento.")).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Registrar mi resultado" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reintentar" }));
  });
});

describe("PortalWods · mi historial", () => {
  const history = [
    meResult(1, { wod_id: "e0e0e0e0-0000-4000-8000-000000000001", wod_title: "Grace", wod_date: "2026-10-14", status: "validated", seconds: 298, level: "rx" }),
    meResult(2, { wod_id: "e0e0e0e0-0000-4000-8000-000000000002", wod_title: "AMRAP 12", wod_date: "2026-10-16", score_type: "rounds_reps", seconds: null, rounds: 7, reps: 12, status: "pending", level: "scaled" }),
    meResult(3, { wod_id: "e0e0e0e0-0000-4000-8000-000000000003", wod_title: "Chipper 18-10", wod_date: "2026-10-18", status: "rejected", reject_reason: "duplicado", seconds: 1334 }),
  ];

  it("lista título, fecha, marca con nivel y estado de cada resultado", async () => {
    setup({ wod: null, results: history });

    const list = await screen.findByRole("list", { name: "Mis resultados" });
    const rowOf = (title: string): HTMLElement => within(list).getByText(title).closest("li") as HTMLElement;
    const grace = rowOf("Grace");
    expect(within(grace).getByText("4:58 · RX")).toBeInTheDocument();
    expect(within(grace).getByText("Validado")).toBeInTheDocument();
    expect(within(grace).getByText("14 oct 2026")).toBeInTheDocument();
    const amrap = rowOf("AMRAP 12");
    expect(within(amrap).getByText("7 + 12 · Escalado")).toBeInTheDocument();
    expect(within(amrap).getByText("Por validar")).toBeInTheDocument();
    const chipper = rowOf("Chipper 18-10");
    expect(within(chipper).getByText("Descartado")).toBeInTheDocument();
    expect(within(chipper).getByText("Ya existía un resultado tuyo de este WOD.")).toBeInTheDocument();
  });

  it("sin resultados dice «Aún no tienes resultados» con qué hacer", async () => {
    setup({ wod: null, results: [] });

    expect(await screen.findByText("Aún no tienes resultados")).toBeInTheDocument();
    expect(screen.getByText(/Cuando envíes tu marca/)).toBeInTheDocument();
  });

  it("«Cargar más» pide la siguiente página sin perder lo cargado", async () => {
    const many = Array.from({ length: 30 }, (_, i) =>
      meResult(i + 1, { wod_id: `e0e0e0e0-0000-4000-8000-${String(i + 1).padStart(12, "0")}`, wod_title: `WOD ${String(i + 1)}`, wod_date: "2026-10-10", status: "validated" }),
    );
    const { user, mock } = setup({ wod: null, results: many });

    expect(await screen.findAllByRole("listitem")).toHaveLength(25);
    await user.click(screen.getByRole("button", { name: "Cargar más" }));
    await waitFor(() => {
      expect(screen.getAllByRole("listitem")).toHaveLength(30);
    });
    expect(screen.queryByRole("button", { name: "Cargar más" })).not.toBeInTheDocument();
    expect(mock.callsTo(RESULTS_KEY).map((call) => new URL(call.url, "http://apex.test").searchParams.get("offset"))).toEqual(["0", "25"]);
  });

  it("un 403 explica que la cuenta no es de un socio y no ofrece reintentar", async () => {
    setup({ extra: { [WOD_KEY]: apiError(403, "forbidden"), [RESULTS_KEY]: apiError(403, "forbidden") } });

    expect(await screen.findByText("Esta cuenta no tiene un perfil de socio.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reintentar" })).not.toBeInTheDocument();
  });
});

describe("PortalWods · accesibilidad", () => {
  it("el formulario y el historial no tienen violaciones", async () => {
    const { container } = setup({ wod: wod({ time_cap_s: 1200 }), results: [meResult(1, { wod_id: "e0e0e0e0-0000-4000-8000-000000000001", wod_title: "Grace", wod_date: "2026-10-14", status: "validated" })] });

    await screen.findByRole("form", { name: "Registrar mi resultado" });
    await screen.findByRole("list", { name: "Mis resultados" });
    expect(await axe(container)).toHaveNoViolations();
  });

  it("lista los movimientos con su carga: hombres y mujeres, solo una o ninguna", async () => {
    setup({
      wod: wod({
        movements: [
          { position: 1, movement_name: "Thruster", reps: "21", load_rx_m_g: 43_000, load_rx_f_g: 29_000, is_primary: true, notes: "" },
          { position: 2, movement_name: "Pull-up", reps: "12", load_rx_m_g: null, load_rx_f_g: null, is_primary: false, notes: "" },
          { position: 3, movement_name: "Clean", reps: "9", load_rx_m_g: 60_000, load_rx_f_g: null, is_primary: false, notes: "" },
        ],
      }),
    });

    const list = await screen.findByRole("list", { name: "Movimientos" });
    expect(within(list).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["21 Thruster · 43 kg / 29 kg", "12 Pull-up", "9 Clean · 60 kg"]);
  });

  it("un WOD sin descripción, sin movimientos, sin límite y sin benchmark muestra solo lo que tiene", async () => {
    setup({ wod: wod({ description: "", movements: [], time_cap_s: null, benchmark_id: null, benchmark_name: null }) });

    const card = await screen.findByRole("region", { name: "WOD de hoy" });
    expect(within(card).queryByRole("list", { name: "Movimientos" })).not.toBeInTheDocument();
    expect(within(card).queryByText("Benchmark")).not.toBeInTheDocument();
    expect(within(card).queryByText(/^Límite/)).not.toBeInTheDocument();
    expect(within(card).queryByText(/^3 rondas por tiempo/)).not.toBeInTheDocument();
    expect(within(card).getByText("Por tiempo")).toBeInTheDocument();
  });

  it("un WOD de benchmark lo rotula «Benchmark»", async () => {
    setup();

    const card = await screen.findByRole("region", { name: "WOD de hoy" });
    expect(within(card).getByText("Benchmark")).toBeInTheDocument();
  });
});
