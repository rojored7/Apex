// S10-F2 · US-189 (Portal_WODs.html): el formulario con el que el socio envía su marca (POST /me/results).
// - El cuerpo es la marca del contrato (gramos enteros, sin member_id): lo que no es del tipo de marca viaja en null.
// - «No terminé» (con time cap), nivel y errores del servidor en palabras de la pantalla; sin doble envío.
// - El portal no recibe los ids de los movimientos (S10-D29): «Escalado» no pregunta qué se escaló.
import { cleanup, screen, waitFor } from "@testing-library/react";
import { axe } from "vitest-axe";
import type { MockHandler } from "../../../test/server";
import { apiError, freezeToday, meResult, renderPortal, RESULTS_PATH, WOD_ID, wod } from "../../../test/portal";
import { ResultForm } from "./ResultForm";

const SUBMIT_KEY = `POST ${RESULTS_PATH}`;
const CREATED = { status: 201, body: meResult(1) } as const;

function setup(today = wod(), reply: MockHandler = CREATED) {
  return renderPortal(<ResultForm wod={today} />, { handlers: { [SUBMIT_KEY]: reply } });
}

const send = () => screen.getByRole("button", { name: "Enviar" });

beforeEach(() => {
  freezeToday();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("ResultForm · cuerpo del envío", () => {
  it("por tiempo: «11:42» viaja como 702 segundos con nivel RX y sin member_id", async () => {
    const { user, mock } = setup();

    await user.type(screen.getByLabelText("Tiempo (mm:ss)"), "11:42");
    await user.click(send());

    await waitFor(() => {
      expect(mock.callsTo(SUBMIT_KEY)).toHaveLength(1);
    });
    expect(mock.callsTo(SUBMIT_KEY)[0]?.body).toEqual({ wod_id: WOD_ID, level: "rx", seconds: 702, rounds: null, reps: null, load_g: null, capped: false, scaled_movement_ids: [] });
  });

  it("rondas + repeticiones, repeticiones y carga (en gramos) llevan solo su marca", async () => {
    const rounds = setup(wod({ score_type: "rounds_reps" }));
    await rounds.user.type(screen.getByLabelText("Rondas"), "7");
    await rounds.user.type(screen.getByLabelText("Repeticiones"), "12");
    await rounds.user.click(send());
    await waitFor(() => {
      expect(rounds.mock.callsTo(SUBMIT_KEY)).toHaveLength(1);
    });
    expect(rounds.mock.callsTo(SUBMIT_KEY)[0]?.body).toMatchObject({ seconds: null, rounds: 7, reps: 12, load_g: null, capped: false });
    cleanup();

    const reps = setup(wod({ score_type: "reps" }));
    await reps.user.type(screen.getByLabelText("Repeticiones"), "135");
    await reps.user.click(send());
    await waitFor(() => {
      expect(reps.mock.callsTo(SUBMIT_KEY)).toHaveLength(1);
    });
    expect(reps.mock.callsTo(SUBMIT_KEY)[0]?.body).toMatchObject({ seconds: null, rounds: null, reps: 135, load_g: null });
    cleanup();

    const load = setup(wod({ score_type: "load" }));
    await load.user.type(screen.getByLabelText("Carga (kg)"), "102,5");
    await load.user.click(send());
    await waitFor(() => {
      expect(load.mock.callsTo(SUBMIT_KEY)).toHaveLength(1);
    });
    expect(load.mock.callsTo(SUBMIT_KEY)[0]?.body).toMatchObject({ seconds: null, rounds: null, reps: null, load_g: 102_500 });
  });

  it("«No terminé» pide las repeticiones completadas y envía capped sin tiempo", async () => {
    const { user, mock } = setup(wod({ time_cap_s: 1200 }));

    await user.click(screen.getByRole("button", { name: "No terminé" }));
    expect(screen.queryByLabelText("Tiempo (mm:ss)")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Repeticiones completadas"), "135");
    await user.click(send());

    await waitFor(() => {
      expect(mock.callsTo(SUBMIT_KEY)).toHaveLength(1);
    });
    expect(mock.callsTo(SUBMIT_KEY)[0]?.body).toMatchObject({ seconds: null, reps: 135, capped: true });
  });

  it("elegir RX+ o Escalado cambia el nivel y no pregunta qué se escaló", async () => {
    const { user, mock } = setup();

    await user.click(screen.getByRole("radio", { name: "Escalado" }));
    expect(screen.queryByRole("group", { name: "¿Qué escaló?" })).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Tiempo (mm:ss)"), "15:00");
    await user.click(send());

    await waitFor(() => {
      expect(mock.callsTo(SUBMIT_KEY)).toHaveLength(1);
    });
    expect(mock.callsTo(SUBMIT_KEY)[0]?.body).toMatchObject({ level: "scaled", seconds: 900, scaled_movement_ids: [] });
  });
});

describe("ResultForm · validación y errores", () => {
  it("un tiempo mal escrito no se envía y explica qué hacer", async () => {
    const { user, mock } = setup();

    await user.type(screen.getByLabelText("Tiempo (mm:ss)"), "1142");
    await user.click(send());

    expect(await screen.findByText("Escribe el tiempo como mm:ss, por ejemplo 11:42.")).toBeInTheDocument();
    expect(mock.callsTo(SUBMIT_KEY)).toHaveLength(0);
  });

  it("un tiempo sobre el límite manda a «No terminé», no a «No terminó»", async () => {
    const { user } = setup(wod({ time_cap_s: 1200 }));

    await user.type(screen.getByLabelText("Tiempo (mm:ss)"), "25:00");
    await user.click(send());

    expect(await screen.findByText("El tiempo supera el límite de 20:00. Marca «No terminé».")).toBeInTheDocument();
  });

  it.each([
    [409, "result_exists", undefined, "Ya tienes un resultado de este WOD. Actualizamos tu lista."],
    [422, "validation_error", "wod_id", "Solo puedes enviar el resultado del WOD de hoy o de los últimos 7 días."],
    [422, "validation_error", "seconds", "Revisa la marca: el servidor no la aceptó. Corrígela y vuelve a enviar."],
    [422, "wod_not_scored", undefined, "Este WOD no registra resultados."],
    [404, "not_found", undefined, "Este WOD ya no existe. Actualiza la página."],
    [403, "forbidden", undefined, "Esta cuenta no tiene un perfil de socio."],
    [500, "internal_error", undefined, "No pudimos enviar tu resultado. Intenta de nuevo en un momento."],
  ] as const)("un %s %s (%s) se explica en palabras de la pantalla", async (status, code, field, message) => {
    const { user } = setup(wod(), { status, body: { error: { code, message: "Mensaje del api.", ...(field ? { field } : {}) } } });

    await user.type(screen.getByLabelText("Tiempo (mm:ss)"), "11:42");
    await user.click(send());

    expect(await screen.findByRole("alert")).toHaveTextContent(message);
  });

  it("un 429 dice cuánto esperar", async () => {
    const { user } = setup(wod(), apiError(429, "rate_limited", { "Retry-After": "30" }));

    await user.type(screen.getByLabelText("Tiempo (mm:ss)"), "11:42");
    await user.click(send());

    expect(await screen.findByRole("alert")).toHaveTextContent("Enviaste muchos resultados seguidos. Espera 30 segundos e intenta de nuevo.");
  });

  it("mientras envía el botón queda ocupado y un segundo clic no manda otra petición", async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { user, mock } = setup(wod(), (async () => {
      await gate;
      return CREATED;
    }));

    await user.type(screen.getByLabelText("Tiempo (mm:ss)"), "11:42");
    await user.click(send());
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Enviar/ })).toBeDisabled();
    });
    await user.click(screen.getByRole("button", { name: /Enviar/ }));
    release();

    await waitFor(() => {
      expect(mock.callsTo(SUBMIT_KEY)).toHaveLength(1);
    });
  });
});

describe("ResultForm · accesibilidad", () => {
  it("el formulario no tiene violaciones de accesibilidad", async () => {
    const { container } = setup(wod({ time_cap_s: 1200 }));

    expect(await axe(container)).toHaveNoViolations();
  });
});
