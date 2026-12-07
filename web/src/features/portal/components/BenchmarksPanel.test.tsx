// S10-F5 (cobertura del portal): «Benchmarks» de Mi progreso. Lo que ve el socio al abrir una fila: la serie por tipo de marca,
// el singular de «1 intento», la nota de intentos recortados, el estado de carga y el error de la serie.
import { cleanup, screen, waitFor } from "@testing-library/react";
import {
  apiError,
  BENCHMARK_ID,
  BENCHMARKS_PATH,
  benchmarkPath,
  benchmarkSeries,
  meBenchmarkRow,
  renderPortal,
  sliceReply,
  type PortalBenchmarkFixture,
  type PortalHandlers,
} from "../../../test/portal";
import { BenchmarksPanel } from "./BenchmarksPanel";

const BENCHMARKS_KEY = `GET ${BENCHMARKS_PATH}`;
const SERIES_KEY = `GET ${benchmarkPath(BENCHMARK_ID)}`;

type Attempt = PortalBenchmarkFixture["attempts"][number];

const attempt = (overrides: Partial<Attempt> = {}): Attempt => ({
  level: "rx",
  seconds: null,
  rounds: null,
  reps: null,
  load_g: null,
  capped: false,
  wod_id: "b0b0b0b0-0000-4000-8000-000000000009",
  wod_date: "2026-03-12",
  is_best: false,
  level_changed: false,
  ...overrides,
});

function setup(
  row = meBenchmarkRow(),
  extra: PortalHandlers = {},
) {
  return renderPortal(<BenchmarksPanel />, {
    handlers: {
      [BENCHMARKS_KEY]: (call) => sliceReply(call, [row]),
      [SERIES_KEY]: { status: 200, body: benchmarkSeries() },
      ...extra,
    },
  });
}

afterEach(() => {
  cleanup();
});

describe("BenchmarksPanel · lista", () => {
  it("un solo intento dice «1 intento» en singular", async () => {
    setup(meBenchmarkRow({ attempts: 1 }));

    expect(await screen.findByText(/^1 intento · último /)).toBeInTheDocument();
  });

  it("varios intentos dicen «2 intentos» y la marca con su nivel", async () => {
    setup();

    expect(await screen.findByText(/^2 intentos · último /)).toBeInTheDocument();
    expect(screen.getByText("11:42 · RX")).toBeInTheDocument();
  });

  it("un benchmark con un tipo de marca que la pantalla no lee muestra un guion", async () => {
    setup(meBenchmarkRow({ score_type: "otro_tipo" }));

    const row = await screen.findByRole("button", { name: /Helen/ });
    expect(row).toHaveTextContent("—");
    expect(row).not.toHaveTextContent("11:42");
  });

  it("sin benchmarks explica cuándo aparecerán", async () => {
    renderPortal(<BenchmarksPanel />, {
      handlers: { [BENCHMARKS_KEY]: (call) => sliceReply(call, []) },
    });

    expect(await screen.findByText("Aún no tienes benchmarks")).toBeInTheDocument();
  });
});

describe("BenchmarksPanel · serie de intentos", () => {
  it("al abrir la fila dice «Cargando tus intentos…» y luego los lista con «Mejor» y el nivel", async () => {
    let release: (() => void) | undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { user } = setup(meBenchmarkRow(), {
      [SERIES_KEY]: async () => {
        await gate;
        return {
          status: 200,
          body: benchmarkSeries({
            attempts: [
              attempt({ seconds: 760, wod_date: "2026-02-01", level: "scaled" }),
              attempt({ seconds: 702, wod_date: "2026-03-12", is_best: true }),
            ],
          }),
        };
      },
    });

    await user.click(await screen.findByRole("button", { name: /Helen/ }));
    expect(await screen.findByText("Cargando tus intentos…")).toBeInTheDocument();
    release?.();

    const list = await screen.findByRole("list", { name: "Mis intentos de Helen" });
    expect(list).toHaveTextContent("11:42");
    expect(list).toHaveTextContent("12:40");
    expect(list).toHaveTextContent("Escalado");
    expect(list).toHaveTextContent("Mejor");
    expect(screen.queryByText("Cargando tus intentos…")).not.toBeInTheDocument();
  });

  it("la serie con intentos recortados lo avisa", async () => {
    const { user } = setup(meBenchmarkRow(), {
      [SERIES_KEY]: {
        status: 200,
        body: benchmarkSeries({ truncated: true }),
      },
    });

    await user.click(await screen.findByRole("button", { name: /Helen/ }));

    expect(await screen.findByText("Mostramos tus intentos más recientes.")).toBeInTheDocument();
  });

  it("una serie de carga dibuja los kilos de cada intento", async () => {
    const { user } = setup(meBenchmarkRow({ name: "Max Clean", score_type: "load" }), {
      [SERIES_KEY]: {
        status: 200,
        body: benchmarkSeries({
          name: "Max Clean",
          score_type: "load",
          attempts: [
            attempt({ load_g: 80_000, wod_date: "2026-01-10" }),
            attempt({ load_g: 90_000, wod_date: "2026-02-10", is_best: true }),
          ],
        }),
      },
    });

    await user.click(await screen.findByRole("button", { name: /Max Clean/ }));

    expect(await screen.findByRole("img", { name: /Max Clean: 2 puntos/ })).toBeInTheDocument();
    const list = screen.getByRole("list", { name: "Mis intentos de Max Clean" });
    expect(list).toHaveTextContent("80 kg");
    expect(list).toHaveTextContent("90 kg");
  });

  it("una serie de repeticiones dibuja las repeticiones de cada intento", async () => {
    const { user } = setup(meBenchmarkRow({ name: "Max Reps", score_type: "reps" }), {
      [SERIES_KEY]: {
        status: 200,
        body: benchmarkSeries({
          name: "Max Reps",
          score_type: "reps",
          attempts: [attempt({ reps: 40, is_best: true })],
        }),
      },
    });

    await user.click(await screen.findByRole("button", { name: /Max Reps/ }));

    expect(await screen.findByRole("img", { name: /Max Reps: 1 punto/ })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Mis intentos de Max Reps" })).toHaveTextContent("40");
  });

  it("una serie de rondas y repeticiones dibuja solo los intentos con rondas", async () => {
    const { user } = setup(meBenchmarkRow({ name: "Cindy", score_type: "rounds_reps" }), {
      [SERIES_KEY]: {
        status: 200,
        body: benchmarkSeries({
          name: "Cindy",
          score_type: "rounds_reps",
          attempts: [
            attempt({ rounds: 18, reps: 5, wod_date: "2026-01-10" }),
            attempt({ rounds: null, reps: null, wod_date: "2026-02-10" }),
            attempt({ rounds: 20, reps: null, wod_date: "2026-03-10", is_best: true }),
          ],
        }),
      },
    });

    await user.click(await screen.findByRole("button", { name: /Cindy/ }));

    expect(await screen.findByRole("img", { name: /Cindy: 2 puntos/ })).toBeInTheDocument();
  });

  it("un intento de tiempo sin marca (DNF) no se dibuja pero sí se lista", async () => {
    const { user } = setup(meBenchmarkRow(), {
      [SERIES_KEY]: {
        status: 200,
        body: benchmarkSeries({
          attempts: [
            attempt({ seconds: null, capped: true, reps: 120, wod_date: "2026-01-10" }),
            attempt({ seconds: 702, wod_date: "2026-03-12", is_best: true }),
          ],
        }),
      },
    });

    await user.click(await screen.findByRole("button", { name: /Helen/ }));

    expect(await screen.findByRole("img", { name: /Helen: 1 punto/ })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Mis intentos de Helen" }).children).toHaveLength(2);
  });

  it("si la serie falla, lo dice sin el texto del api y cerrar la fila la oculta", async () => {
    const { user } = setup(meBenchmarkRow(), {
      [SERIES_KEY]: apiError(500, "internal_error"),
    });

    const row = await screen.findByRole("button", { name: /Helen/ });
    await user.click(row);

    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cargar tus intentos de este benchmark.");
    expect(screen.queryByText("Mensaje del api.")).not.toBeInTheDocument();

    await user.click(row);
    await waitFor(() => {
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });
  });
});
