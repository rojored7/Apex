// S10-F3 · US-191 (Portal_Progreso.html): «Mi progreso» del socio en cuatro pestañas (`?tab=`): Récords, RMs, Benchmarks y Medidas.
// - GET /me/records, /me/rms, /me/benchmarks y /me/metrics; cada pestaña pide lo suyo SOLO al abrirse.
// - Medidas son datos de salud en claro: la consulta no queda en la caché al salir (gcTime 0) y no se relee al enfocar la ventana.
// - Cada medida dice quién la registró («Registrado por ti» o «Registrado por tu coach»), con texto y no solo con color.
// - Carga con estado anunciado, vacío con texto, error con Reintentar y accesibilidad.
import { focusManager } from "@tanstack/react-query";
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import { axe } from "vitest-axe";
import {
  apiError,
  BENCHMARK_ID,
  BENCHMARKS_PATH,
  benchmarkPath,
  benchmarkSeries,
  freezeToday,
  meBenchmarkRow,
  meMetric,
  meRecord,
  meRm,
  METRICS_PATH,
  RECORDS_PATH,
  renderPortal,
  RMS_PATH,
  sliceReply,
  type PortalHandlers,
} from "../../../test/portal";
import { ProgressTabs } from "./ProgressTabs";

const RECORDS_KEY = `GET ${RECORDS_PATH}`;
const RMS_KEY = `GET ${RMS_PATH}`;
const BENCHMARKS_KEY = `GET ${BENCHMARKS_PATH}`;
const METRICS_KEY = `GET ${METRICS_PATH}`;
const SERIES_KEY = `GET ${benchmarkPath(BENCHMARK_ID)}`;

function setup(
  route = "/mi/progreso",
  extra: PortalHandlers = {},
  data: { metrics?: readonly unknown[]; records?: readonly unknown[] } = {},
) {
  const { metrics = [meMetric()], records = [meRecord(1)] } = data;
  return renderPortal(<ProgressTabs />, {
    route,
    handlers: {
      [RECORDS_KEY]: (call) => sliceReply(call, records),
      [RMS_KEY]: (call) =>
        sliceReply(call, [
          meRm(1),
          meRm(2, {
            movement_name: "Deadlift",
            value_g: 110_000,
            achieved_on: "2026-09-04",
          }),
        ]),
      [BENCHMARKS_KEY]: (call) => sliceReply(call, [meBenchmarkRow()]),
      [SERIES_KEY]: { status: 200, body: benchmarkSeries() },
      [METRICS_KEY]: (call) => sliceReply(call, metrics),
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

describe("ProgressTabs · pestañas en la URL", () => {
  it("abre en «Récords» sin pedir las medidas", async () => {
    const { mock } = setup();

    expect(await screen.findByText("Back Squat 1RM")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Récords" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getAllByRole("tab").map((tab) => tab.textContent)).toEqual([
      "Récords",
      "RMs",
      "Benchmarks",
      "Medidas",
    ]);
    expect(mock.callsTo(METRICS_KEY)).toHaveLength(0);
    expect(mock.callsTo(RMS_KEY)).toHaveLength(0);
  });

  it.each([
    ["rms", "RMs", "Deadlift"],
    ["benchmarks", "Benchmarks", "Helen"],
    ["metrics", "Medidas", "Registra tu peso"],
  ])("?tab=%s abre «%s»", async (tab, label, text) => {
    setup(`/mi/progreso?tab=${tab}`);

    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: label })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("«Medidas» pide /me/metrics solo cuando se abre la pestaña y deja la pestaña en la URL", async () => {
    const { user, mock } = setup();
    await screen.findByText("Back Squat 1RM");
    expect(mock.callsTo(METRICS_KEY)).toHaveLength(0);

    await user.click(screen.getByRole("tab", { name: "Medidas" }));

    await waitFor(() => {
      expect(mock.callsTo(METRICS_KEY)).toHaveLength(1);
    });
    expect(screen.getByTestId("where")).toHaveTextContent(
      "/mi/progreso?tab=metrics",
    );
    expect(await screen.findByText("61,8 kg")).toBeInTheDocument();
  });
});

describe("ProgressTabs · Medidas (datos de salud)", () => {
  it("la consulta no queda en la caché al salir de la pestaña (gcTime 0)", async () => {
    const { user, queryClient } = setup("/mi/progreso?tab=metrics");
    await screen.findByText("61,8 kg");
    expect(
      queryClient
        .getQueryCache()
        .findAll({ queryKey: ["portal-health", "metrics"] }),
    ).toHaveLength(1);

    await user.click(screen.getByRole("tab", { name: "Récords" }));

    await waitFor(() => {
      expect(
        queryClient
          .getQueryCache()
          .findAll({ queryKey: ["portal-health", "metrics"] }),
      ).toHaveLength(0);
    });
  });

  it("no se relee al volver a enfocar la ventana", async () => {
    const { mock } = setup("/mi/progreso?tab=metrics");
    await screen.findByText("61,8 kg");

    act(() => {
      focusManager.setFocused(false);
      focusManager.setFocused(true);
    });

    await Promise.resolve();
    expect(mock.callsTo(METRICS_KEY)).toHaveLength(1);
  });

  it("dice quién registró cada medida: «Registrado por ti» o «Registrado por tu coach»", async () => {
    setup(
      "/mi/progreso?tab=metrics",
      {},
      {
        metrics: [
          meMetric(),
          meMetric({
            measured_on: "2026-09-01",
            weight_g: 63_000,
            recorded_by_me: false,
          }),
        ],
      },
    );

    const own = (await screen.findByText("61,8 kg")).closest("li");
    const staff = screen.getByText("63,0 kg").closest("li");
    expect(own).not.toBeNull();
    expect(staff).not.toBeNull();
    expect(
      within(own as HTMLElement).getByText("Registrado por ti"),
    ).toBeInTheDocument();
    expect(
      within(staff as HTMLElement).getByText("Registrado por tu coach"),
    ).toBeInTheDocument();
  });

  it("muestra la estatura, el % de grasa y las notas que tomó el coach", async () => {
    setup(
      "/mi/progreso?tab=metrics",
      {},
      {
        metrics: [
          meMetric({
            height_cm: 168,
            body_fat_pct: 24,
            notes: "Antes de la competencia",
            recorded_by_me: false,
          }),
        ],
      },
    );

    expect(await screen.findByText("Estatura 168 cm")).toBeInTheDocument();
    expect(screen.getByText("Grasa 24 %")).toBeInTheDocument();
    expect(screen.getByText("Antes de la competencia")).toBeInTheDocument();
  });

  it("dibuja la evolución del peso con su descripción y trae el formulario para registrar", async () => {
    setup(
      "/mi/progreso?tab=metrics",
      {},
      {
        metrics: [
          meMetric(),
          meMetric({ measured_on: "2026-09-01", weight_g: 63_000 }),
        ],
      },
    );

    expect(
      await screen.findByRole("img", { name: /Peso: 2 puntos/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("form", { name: "Registrar mi peso" }),
    ).toBeInTheDocument();
  });

  it("sin medidas explica que aún no hay y sigue ofreciendo el formulario", async () => {
    setup("/mi/progreso?tab=metrics", {}, { metrics: [] });

    expect(
      await screen.findByText("Aún no tienes medidas"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("form", { name: "Registrar mi peso" }),
    ).toBeInTheDocument();
  });

  it("un 409 `consent_required` al leer explica cómo seguir", async () => {
    setup("/mi/progreso?tab=metrics", {
      [METRICS_KEY]: apiError(409, "consent_required"),
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "autorización de datos",
    );
  });

  it("con el custodio de llaves sellado (503 `crypto_unavailable`) lo dice y ofrece Reintentar", async () => {
    const { user, mock } = setup("/mi/progreso?tab=metrics", {
      [METRICS_KEY]: apiError(503, "crypto_unavailable"),
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "no está disponible",
    );
    await user.click(screen.getByRole("button", { name: "Reintentar" }));
    await waitFor(() => {
      expect(mock.callsTo(METRICS_KEY)).toHaveLength(2);
    });
  });
});

describe("ProgressTabs · Récords, RMs y Benchmarks", () => {
  it("Récords: título, valor, fecha y «Actual» con texto; un récord anterior no lo lleva", async () => {
    setup(
      "/mi/progreso",
      {},
      {
        records: [
          meRecord(1),
          meRecord(2, {
            id: "e0e0e0e0-0000-4000-8000-0000000000aa",
            value_g: 80_000,
            achieved_on: "2026-07-12",
            is_current: false,
          }),
        ],
      },
    );

    expect(await screen.findAllByText("Back Squat 1RM")).toHaveLength(2);
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(
      within(rows[0] as HTMLElement).getByText("85 kg"),
    ).toBeInTheDocument();
    expect(
      within(rows[0] as HTMLElement).getByText("19 oct 2026"),
    ).toBeInTheDocument();
    expect(
      within(rows[0] as HTMLElement).getByText("Actual"),
    ).toBeInTheDocument();
    expect(
      within(rows[1] as HTMLElement).queryByText("Actual"),
    ).not.toBeInTheDocument();
  });

  it("Récords de un benchmark muestran la marca con su nivel", async () => {
    setup(
      "/mi/progreso",
      {},
      {
        records: [
          meRecord(3, {
            kind: "benchmark",
            movement_id: null,
            movement_name: null,
            benchmark_id: BENCHMARK_ID,
            benchmark_name: "Helen",
            score_type: "time",
            value_g: null,
            level: "rx",
            seconds: 702,
          }),
        ],
      },
    );

    expect(await screen.findByText("Helen")).toBeInTheDocument();
    expect(screen.getByText("11:42 · RX")).toBeInTheDocument();
  });

  it("Récords sin datos dice cómo aparecen", async () => {
    setup("/mi/progreso", {}, { records: [] });

    expect(
      await screen.findByText("Aún no tienes récords"),
    ).toBeInTheDocument();
  });

  it("Récords pagina con «Cargar más»", async () => {
    const many = Array.from({ length: 30 }, (_, i) =>
      meRecord(i + 1, { movement_name: `Movimiento ${String(i + 1)}` }),
    );
    const { user, mock } = setup("/mi/progreso", {}, { records: many });

    await screen.findByText("Movimiento 1 1RM");
    await user.click(screen.getByRole("button", { name: "Cargar más" }));

    expect(await screen.findByText("Movimiento 30 1RM")).toBeInTheDocument();
    expect(
      mock
        .callsTo(RECORDS_KEY)
        .map((call) =>
          new URL(call.url, "http://apex.test").searchParams.get("offset"),
        ),
    ).toEqual(["0", "25"]);
  });

  it("RMs: movimiento, carga y fecha", async () => {
    setup("/mi/progreso?tab=rms");

    expect(await screen.findByText("Deadlift")).toBeInTheDocument();
    expect(screen.getByText("110 kg")).toBeInTheDocument();
    expect(screen.getByText("4 sept 2026")).toBeInTheDocument();
  });

  it("Benchmarks: la fila abre la serie del benchmark con su gráfica y sus intentos", async () => {
    const { user, mock } = setup("/mi/progreso?tab=benchmarks");

    await user.click(await screen.findByRole("button", { name: /Helen/ }));

    expect(
      await screen.findByRole("img", { name: /Helen: 1 punto/ }),
    ).toBeInTheDocument();
    expect(mock.callsTo(SERIES_KEY)).toHaveLength(1);
    expect(screen.getByText("12 mar 2026 · RX")).toBeInTheDocument();
  });

  it.each([
    ["rms", RMS_KEY, "No pudimos cargar tus RMs"],
    ["benchmarks", BENCHMARKS_KEY, "No pudimos cargar tus benchmarks"],
    ["", RECORDS_KEY, "No pudimos cargar tus récords"],
  ])(
    "un fallo de la pestaña %s dice qué pasó y ofrece Reintentar",
    async (tab, key, text) => {
      const { user, mock } = setup(
        tab === "" ? "/mi/progreso" : `/mi/progreso?tab=${tab}`,
        { [key]: apiError(500, "internal_error") },
      );

      expect(await screen.findByRole("alert")).toHaveTextContent(text);
      await user.click(screen.getByRole("button", { name: "Reintentar" }));
      await waitFor(() => {
        expect(mock.callsTo(key)).toHaveLength(2);
      });
    },
  );

  it("anuncia la carga con un estado y no muestra un vacío mientras tanto", () => {
    setup();

    expect(screen.getByRole("status")).toHaveTextContent("Cargando");
    expect(screen.queryByText("Aún no tienes récords")).not.toBeInTheDocument();
  });
});

describe("ProgressTabs · accesibilidad", () => {
  it.each(["", "?tab=rms", "?tab=benchmarks", "?tab=metrics"])(
    "sin violaciones de axe en /mi/progreso%s",
    async (query) => {
      const { container } = setup(`/mi/progreso${query}`);
      await screen.findByRole("tabpanel");
      await waitFor(() => {
        expect(screen.queryByText(/^Cargando/)).not.toBeInTheDocument();
      });

      expect(await axe(container)).toHaveNoViolations();
    },
  );
});
