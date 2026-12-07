// S10-F4 · US-192 (Portal_Datos.html): la pantalla «Yo» reúne Mis datos, los accesos (avisos, contraseña, autorización, instalar la app) y «Cerrar sesión».
// - Una sola lectura de GET /me para el formulario y la fila de autorización.
// - «Cambiar contraseña» e «Instalar la app» se abren dentro de la pantalla; «Mis avisos» lleva a /mi/avisos.
// - Con el manifiesto web mínimo la app se puede instalar: la guía dice cómo en Android y en iPhone, sin prometer funcionar sin conexión.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { axe } from "vitest-axe";
import { resetSessionForTests } from "../../../core/auth/session";
import { meProfile, PROFILE_PATH, renderPortal } from "../../../test/portal";
import { signInAs } from "../../../test/session";
import PortalData from "./PortalData";

const GET_KEY = `GET ${PROFILE_PATH}`;

function setup() {
  signInAs("member", { memberId: "m-1" });
  return renderPortal(<PortalData />, {
    route: "/mi/datos",
    handlers: {
      [GET_KEY]: { status: 200, body: meProfile() },
      "POST /auth/logout": { status: 204 },
    },
  });
}

afterEach(() => {
  cleanup();
  resetSessionForTests();
  vi.unstubAllGlobals();
});

describe("PortalData", () => {
  it("tiene el título «Yo», el formulario de datos y una sola lectura de GET /me", async () => {
    const { mock } = setup();

    expect(screen.getByRole("heading", { level: 1, name: "Yo" })).toBeInTheDocument();
    expect(await screen.findByRole("form", { name: "Mis datos" })).toBeInTheDocument();
    expect(await screen.findByText("Autorizada el 12 mar 2026")).toBeInTheDocument();
    expect(mock.callsTo(GET_KEY)).toHaveLength(1);
  });

  it("«Mis avisos y notificaciones» lleva a /mi/avisos", async () => {
    setup();

    const link = await screen.findByRole("link", { name: /Mis avisos y notificaciones/ });
    expect(link).toHaveAttribute("href", "/mi/avisos");
  });

  it("«Cambiar contraseña» abre el formulario dentro de la pantalla", async () => {
    const { user } = setup();
    await screen.findByRole("form", { name: "Mis datos" });

    expect(screen.queryByLabelText(/^Contraseña actual/)).not.toBeVisible();
    await user.click(screen.getByText("Cambiar contraseña", { selector: "summary *, summary" }));

    expect(screen.getByLabelText(/^Contraseña actual/)).toBeVisible();
  });

  it("«Instalar la app en el celular» explica Android y iPhone", async () => {
    const { user } = setup();
    await screen.findByRole("form", { name: "Mis datos" });

    await user.click(screen.getByText("Instalar la app en el celular"));

    const guide = screen.getByRole("region", { name: "Cómo instalar la app" });
    expect(within(guide).getByText(/Android/)).toBeVisible();
    expect(within(guide).getByText(/iPhone/)).toBeVisible();
    expect(within(guide).getAllByText(/Añadir a pantalla de inicio/)).toHaveLength(2);
  });

  it("«Cerrar sesión» cierra la sesión por el api", async () => {
    const { user, mock } = setup();
    await screen.findByRole("form", { name: "Mis datos" });

    await user.click(screen.getByRole("button", { name: /Cerrar sesión/ }));

    await waitFor(() => {
      expect(mock.callsTo("POST /auth/logout")).toHaveLength(1);
    });
  });

  it("no tiene violaciones de accesibilidad", async () => {
    const { container } = setup();
    await screen.findByRole("form", { name: "Mis datos" });

    expect(await axe(container)).toHaveNoViolations();
  });
});
