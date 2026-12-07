// S10-F7 (US-194, US-195, S10-D41): el editor de plantillas dice qué variables valen para cada evento.
// Una plantilla no tiene evento propio: lo da la regla que la usa, y el api rechaza (422) una variable que no
// vale para el evento de alguna regla. El editor las muestra agrupadas por evento, también en solo lectura.
import { cleanup, screen, within } from "@testing-library/react";
import { VARIABLES_BY_TRIGGER } from "../adminSchemas";
import { mockApi, renderWithProviders } from "../../../test/server";
import { TEMPLATES } from "../../../test/notificationAdmin";
import { TemplateEditor } from "./TemplateEditor";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("TemplateEditor · variables por evento", () => {
  it("VARIABLES_BY_TRIGGER repite lo que valida el api: vencimiento y récord", () => {
    expect(VARIABLES_BY_TRIGGER.membership_expiring).toEqual(["nombre", "plan", "vence", "dias"]);
    expect(VARIABLES_BY_TRIGGER.membership_expired).toEqual(["nombre", "plan", "vence", "dias"]);
    expect(VARIABLES_BY_TRIGGER.personal_record_set).toEqual(["nombre", "movimiento", "marca"]);
  });

  it("editable: las variables de cada evento y la advertencia", () => {
    mockApi({});
    renderWithProviders(<TemplateEditor open onClose={() => undefined} onSaved={() => undefined} />, { role: "admin" });

    const panel = within(screen.getByRole("dialog", { name: "Nueva plantilla" }));
    expect(panel.getByText("Avisos de vencimiento: {nombre}, {plan}, {vence} y {dias}.")).toBeInTheDocument();
    expect(panel.getByText("Aviso de récord: {nombre}, {movimiento} y {marca}.")).toBeInTheDocument();
  });

  it("solo lectura (coach): también las ve, y ninguna variable es un dato cifrado", () => {
    renderWithProviders(<TemplateEditor open readOnly template={TEMPLATES.porVencer} onClose={() => undefined} onSaved={() => undefined} />, { role: "coach" });

    const panel = within(screen.getByRole("dialog", { name: /Plantilla · por_vencer/ }));
    expect(panel.getByText("Aviso de récord: {nombre}, {movimiento} y {marca}.")).toBeInTheDocument();
    const all = Object.values(VARIABLES_BY_TRIGGER).flat();
    for (const forbidden of ["documento", "telefono", "correo", "peso", "altura"]) expect(all).not.toContain(forbidden);
  });
});
