// S10-A2 (S10-D26, S10-D77.8): una cuenta de socio llega sin correo (`email = null`): la lista no
// falla, la nombra «Cuenta de socio» y sus acciones usan ese nombre.
import { cleanup, screen, within } from "@testing-library/react";
import { setViewportWidth } from "../../../test/server";
import { signInAs, signOutForTests } from "../../../test/session";
import { renderUsersPage, USERS, type UserRowFixture } from "../../../test/users";

// El contrato (UserRow.email) admite nulo en una cuenta `member`; el tipo de la fábrica no.
const SOCIO = {
  id: "88888888-8888-4888-8888-888888888888",
  email: null,
  role: "member",
  status: "active",
  member_id: "99999999-9999-4999-8999-999999999999",
  last_login_at: null,
  created_at: "2026-10-01T12:00:00Z",
  active_sessions: 0,
} as unknown as UserRowFixture;

beforeEach(() => {
  setViewportWidth(1440);
  signInAs("admin");
});

afterEach(() => {
  cleanup();
  signOutForTests();
});

describe("UsersPage · cuenta de socio sin correo", () => {
  it("lista la cuenta como «Cuenta de socio» sin romper la página", async () => {
    renderUsersPage("/sistema/usuarios", { rows: [USERS.own, SOCIO] });

    const acciones = await screen.findByRole("group", { name: "Acciones de Cuenta de socio" });
    expect(acciones).toBeInTheDocument();
    expect(within(acciones.closest("tr") as HTMLElement).getByText("Cuenta de socio")).toBeInTheDocument();
    expect(screen.queryByText("null")).not.toBeInTheDocument();
  });
});
