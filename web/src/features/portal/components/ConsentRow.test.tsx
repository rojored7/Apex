// S10-F4 · US-192 (Portal_Datos.html, «Mi autorización de datos (ver)»): la autorización de datos la gestiona el administrador en v1.0 (decisión del usuario):
// el socio solo la VE. La fila no tiene interruptor ni botón: dice cuándo se otorgó, o que no hay una y que se pide en recepción.
import { cleanup, screen } from "@testing-library/react";
import { axe } from "vitest-axe";
import { apiError, meProfile, PROFILE_PATH, renderPortal } from "../../../test/portal";
import { ConsentRow } from "./ConsentRow";

const GET_KEY = `GET ${PROFILE_PATH}`;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ConsentRow", () => {
  it("con autorización dice desde cuándo y no ofrece cambiarla", async () => {
    const { container } = renderPortal(<ConsentRow />, {
      handlers: { [GET_KEY]: { status: 200, body: meProfile() } },
    });

    expect(await screen.findByText("Autorizada el 12 mar 2026")).toBeInTheDocument();
    expect(screen.getByText("Mi autorización de datos")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("sin autorización lo dice con texto y manda a recepción", async () => {
    renderPortal(<ConsentRow />, {
      handlers: { [GET_KEY]: { status: 200, body: meProfile({ data_consent_at: null }) } },
    });

    expect(
      await screen.findByText("Sin autorización registrada. Pídela en recepción."),
    ).toBeInTheDocument();
  });

  it("si no se pudo leer, no inventa un estado", async () => {
    renderPortal(<ConsentRow />, {
      handlers: { [GET_KEY]: apiError(500, "internal_error") },
    });

    expect(await screen.findByText("No pudimos consultarla ahora.")).toBeInTheDocument();
    expect(screen.queryByText(/Autorizada/)).not.toBeInTheDocument();
  });
});
