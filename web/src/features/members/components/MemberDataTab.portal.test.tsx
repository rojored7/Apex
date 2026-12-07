// S10-F6 · US-185: «Acceso al portal» en la pestaña Datos de la ficha, solo para el admin (members.portalAccess).
import { screen } from "@testing-library/react";
import { DETAIL_PATH, renderMemberDetail } from "../../../test/memberDetail";
import { signInAs, signOutForTests } from "../../../test/session";

afterEach(() => {
  signOutForTests();
  vi.unstubAllGlobals();
});

describe("MemberDataTab · Acceso al portal", () => {
  it("el admin lo ve con el estado del socio", async () => {
    signInAs("admin");
    const { mock } = renderMemberDetail();

    expect(await screen.findByRole("region", { name: "Acceso al portal" })).toBeInTheDocument();
    expect(await screen.findByText("Sin acceso")).toBeInTheDocument();
    expect(mock.callsTo(`GET ${DETAIL_PATH}/portal-account`)).toHaveLength(1);
  });

  it("el coach no lo ve y ni siquiera pide el estado", async () => {
    signInAs("coach");
    const { mock } = renderMemberDetail();
    await screen.findByRole("heading", { level: 2, name: "Datos de contacto" });

    expect(screen.queryByRole("region", { name: "Acceso al portal" })).not.toBeInTheDocument();
    expect(mock.callsTo(`GET ${DETAIL_PATH}/portal-account`)).toHaveLength(0);
  });
});
