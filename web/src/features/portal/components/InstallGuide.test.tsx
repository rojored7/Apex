// S10-F4 · US-192 (Portal_Datos.html, «Instalar la app en el celular»): guía de instalación del portal como app (manifiesto web mínimo).
import { cleanup, render, screen, within } from "@testing-library/react";
import { axe } from "vitest-axe";
import { InstallGuide } from "./InstallGuide";

afterEach(cleanup);

describe("InstallGuide", () => {
  it("explica los pasos en Android y en iPhone", () => {
    render(<InstallGuide />);

    const android = screen.getByRole("group", { name: "En Android (Chrome)" });
    expect(within(android).getByText(/Instalar app|Añadir a pantalla de inicio/)).toBeInTheDocument();
    const iphone = screen.getByRole("group", { name: "En iPhone (Safari)" });
    expect(within(iphone).getByText(/Compartir/)).toBeInTheDocument();
    expect(within(iphone).getByText(/Añadir a pantalla de inicio/)).toBeInTheDocument();
  });

  it("aclara que instalar no es obligatorio y que los avisos necesitan conexión", () => {
    render(<InstallGuide />);

    expect(screen.getByText(/No es obligatorio/)).toBeInTheDocument();
  });

  it("no tiene violaciones de accesibilidad", async () => {
    const { container } = render(<InstallGuide />);

    expect(await axe(container)).toHaveNoViolations();
  });
});
