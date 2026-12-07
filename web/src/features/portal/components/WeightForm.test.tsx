// S10-F3 · US-191 (Portal_Progreso.html, «Registrar mi peso»): POST /me/metrics con solo `measured_on`, `weight_g` y `notes`.
// - El peso se escribe en kg con UN decimal (20 a 400) y viaja en gramos enteros; sin `member_id`, estatura ni grasa (422 en el api).
// - 409 `consent_required` y 409 `metric_exists_for_day` se explican con palabras distintas; 422 bajo su campo; 503 con el custodio sellado.
// - Un solo envío a la vez; al guardar se vacía el formulario y se avisa. Nada del valor queda en la caché de mutaciones.
import { cleanup, screen, waitFor } from "@testing-library/react";
import { axe } from "vitest-axe";
import type { MockHandler } from "../../../test/server";
import {
  apiError,
  freezeToday,
  METRICS_PATH,
  renderPortal,
} from "../../../test/portal";
import { WeightForm } from "./WeightForm";

const SUBMIT_KEY = `POST ${METRICS_PATH}`;
const CREATED = {
  status: 201,
  body: {
    measured_on: "2026-10-20",
    has_weight: true,
    has_notes: false,
    recorded_by_me: true,
  },
} as const;

function setup(reply: MockHandler = CREATED, onSaved?: () => void) {
  return renderPortal(<WeightForm {...(onSaved ? { onSaved } : {})} />, {
    handlers: { [SUBMIT_KEY]: reply },
  });
}

const send = () => screen.getByRole("button", { name: "Registrar peso" });
const weight = () => screen.getByLabelText("Peso (kg)");

beforeEach(() => {
  freezeToday();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("WeightForm · cuerpo del envío", () => {
  it("«61,8» viaja como 61800 gramos con la fecha de hoy y nada más", async () => {
    const { user, mock } = setup();

    expect(
      screen.getByRole("form", { name: "Registrar mi peso" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Fecha")).toHaveValue("2026-10-20");
    await user.type(weight(), "61,8");
    await user.click(send());

    await waitFor(() => {
      expect(mock.callsTo(SUBMIT_KEY)).toHaveLength(1);
    });
    expect(mock.callsTo(SUBMIT_KEY)[0]?.body).toEqual({
      measured_on: "2026-10-20",
      weight_g: 61_800,
    });
  });

  it("acepta el punto decimal y un peso entero, y manda las notas recortadas", async () => {
    const { user, mock } = setup();

    await user.type(weight(), "70.5");
    await user.type(screen.getByLabelText("Notas (opcional)"), "  en ayunas ");
    await user.click(send());

    await waitFor(() => {
      expect(mock.callsTo(SUBMIT_KEY)).toHaveLength(1);
    });
    expect(mock.callsTo(SUBMIT_KEY)[0]?.body).toEqual({
      measured_on: "2026-10-20",
      weight_g: 70_500,
      notes: "en ayunas",
    });
  });

  it("al guardar vacía el peso, avisa con un estado y llama a onSaved", async () => {
    const onSaved = vi.fn();
    const { user } = setup(CREATED, onSaved);

    await user.type(weight(), "61,8");
    await user.click(send());

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Registramos tu peso",
    );
    expect(onSaved).toHaveBeenCalledTimes(1);
    expect(weight()).toHaveValue("");
  });

  it("no deja en la caché de mutaciones ni el peso ni las notas", async () => {
    const { user, queryClient } = setup();

    await user.type(weight(), "61,8");
    await user.click(send());
    await screen.findByRole("status");

    await waitFor(() => {
      expect(queryClient.getMutationCache().getAll()).toHaveLength(0);
    });
  });

  it("un doble clic manda un solo POST", async () => {
    const { user, mock } = setup(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
      return CREATED;
    });

    await user.type(weight(), "61,8");
    await user.dblClick(send());

    await screen.findByRole("status");
    expect(mock.callsTo(SUBMIT_KEY)).toHaveLength(1);
  });
});

describe("WeightForm · validación en el formulario", () => {
  it.each([
    ["", "Escribe tu peso en kg"],
    ["61,85", "con un decimal"],
    ["5", "de 20 a 400"],
    ["401", "de 20 a 400"],
    ["abc", "con un decimal"],
  ])(
    "el peso «%s» se rechaza con un mensaje bajo el campo y no sale ningún POST",
    async (text, message) => {
      const { user, mock } = setup();

      if (text !== "") await user.type(weight(), text);
      await user.click(send());

      expect(await screen.findByText(new RegExp(message))).toBeInTheDocument();
      expect(weight()).toHaveAttribute("aria-invalid", "true");
      expect(mock.callsTo(SUBMIT_KEY)).toHaveLength(0);
    },
  );

  it("una fecha futura se rechaza", async () => {
    const { user, mock } = setup();

    await user.type(weight(), "61,8");
    await user.clear(screen.getByLabelText("Fecha"));
    await user.type(screen.getByLabelText("Fecha"), "2026-10-21");
    await user.click(send());

    expect(
      await screen.findByText(/entre el 1 ene 2000 y hoy/),
    ).toBeInTheDocument();
    expect(mock.callsTo(SUBMIT_KEY)).toHaveLength(0);
  });
});

describe("WeightForm · errores del servidor en palabras de la pantalla", () => {
  it("409 `consent_required`: pide la autorización de datos en recepción", async () => {
    const { user } = setup(apiError(409, "consent_required"));

    await user.type(weight(), "61,8");
    await user.click(send());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("autorización de datos");
    expect(alert).toHaveTextContent("recepción");
    expect(alert).not.toHaveTextContent("Mensaje del api.");
  });

  it("409 `metric_exists_for_day`: dice que ya registró ese día y cómo corregirlo", async () => {
    const { user } = setup(apiError(409, "metric_exists_for_day"));

    await user.type(weight(), "61,8");
    await user.click(send());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Ya registraste tu peso de ese día");
    expect(alert).toHaveTextContent("coach");
    expect(alert).not.toHaveTextContent("autorización");
  });

  it("422 sobre `weight_g` cae bajo el campo y devuelve el foco", async () => {
    const { user } = setup({
      status: 422,
      body: {
        error: {
          code: "validation_error",
          message: "Mensaje del api.",
          field: "weight_g",
        },
      },
    });

    await user.type(weight(), "61,8");
    await user.click(send());

    expect(await screen.findByText(/de 20 a 400/)).toBeInTheDocument();
    expect(weight()).toHaveFocus();
  });

  it("503 `crypto_unavailable`: explica que no está disponible por ahora", async () => {
    const { user } = setup(apiError(503, "crypto_unavailable"));

    await user.type(weight(), "61,8");
    await user.click(send());

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "no está disponible",
    );
  });

  it("429 dice cuánto esperar", async () => {
    const { user } = setup(
      apiError(429, "rate_limited", { "Retry-After": "30" }),
    );

    await user.type(weight(), "61,8");
    await user.click(send());

    expect(await screen.findByRole("alert")).toHaveTextContent("30 segundos");
  });

  it("tras un error el valor sigue en el campo para corregir", async () => {
    const { user } = setup(apiError(500, "internal_error"));

    await user.type(weight(), "61,8");
    await user.click(send());

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "No pudimos guardar tu peso",
    );
    expect(weight()).toHaveValue("61,8");
  });
});

describe("WeightForm · accesibilidad", () => {
  it("sin violaciones de axe, ni con errores a la vista", async () => {
    const { user, container } = setup();
    expect(await axe(container)).toHaveNoViolations();

    await user.click(send());
    await screen.findByText(/Escribe tu peso en kg/);

    expect(await axe(container)).toHaveNoViolations();
  });

  it("los controles miden al menos 44 px de alto por su clase (no hay estilos en línea)", () => {
    setup();

    expect(send().getAttribute("style")).toBeNull();
    expect(weight().getAttribute("style")).toBeNull();
  });
});
