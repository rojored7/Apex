// S10-F6 · US-185 (front): «Acceso al portal» de la ficha del socio, solo admin.
// - Cuatro estados desde GET /members/{id}/portal-account: «Sin acceso», «Invitación enviada», «Activo» y «Bloqueado».
// - Crear la cuenta (POST /members/{id}/portal-account) y reenviar la invitación (POST /users/{id}/resend-link).
// - El enlace de activación solo se ofrece para copiar cuando el api respondió `email_sent: false`: existe solo en esa respuesta,
//   se muestra una vez y no queda en la caché, el almacenamiento ni la consola (S10-D28, L-1).
import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "vitest-axe";
import { SessionRoleProvider } from "../../../core/auth";
import { apiError } from "../../../test/memberDetail";
import { mockApi, testQueryClient, type MockHandler } from "../../../test/server";
import { signInAs, signOutForTests } from "../../../test/session";
import { PortalAccess } from "./PortalAccess";

const MEMBER_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const USER_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const ACCOUNT = `/members/${MEMBER_ID}/portal-account`;
const RESEND = `/users/${USER_ID}/resend-link`;
const LINK = "https://apex.test/restablecer/token-secreto-de-prueba";
const EXPIRES = "2026-10-23T15:00:00Z";

type Status = "none" | "invited" | "active" | "locked";
const status = (value: Status) => ({ status: 200, body: { status: value, user_id: value === "none" ? null : USER_ID } });
const created = (emailSent: boolean) => ({ status: 201, body: { user_id: USER_ID, status: "invited", email_sent: emailSent, activation_url: emailSent ? null : LINK, expires_at: EXPIRES } });
const resent = (emailSent: boolean) => ({ status: 200, body: { url: LINK, purpose: "activate", expires_at: EXPIRES, email_sent: emailSent } });

let queryClient: QueryClient;

function setup(handlers: Record<string, MockHandler> = {}) {
  const mock = mockApi({ [`GET ${ACCOUNT}`]: status("none"), ...handlers });
  queryClient = testQueryClient();
  const view = render(
    <QueryClientProvider client={queryClient}>
      <SessionRoleProvider>
        <PortalAccess memberId={MEMBER_ID} />
      </SessionRoleProvider>
    </QueryClientProvider>,
  );
  return { mock, user: userEvent.setup(), ...view };
}

const region = () => screen.findByRole("region", { name: "Acceso al portal" });

beforeEach(() => {
  signInAs("admin");
});

afterEach(() => {
  cleanup();
  signOutForTests();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("PortalAccess · los cuatro estados", () => {
  it("carga con un aviso de estado antes de saber cuál es", async () => {
    setup({ [`GET ${ACCOUNT}`]: () => new Promise(() => undefined) as never });

    expect(await screen.findByRole("status")).toHaveTextContent("Consultando el acceso al portal…");
  });

  it("«Sin acceso»: ofrece «Crear acceso al portal» y dice a dónde va la invitación", async () => {
    setup();
    const box = await region();

    expect(await within(box).findByText("Sin acceso")).toBeInTheDocument();
    expect(within(box).getByRole("button", { name: "Crear acceso al portal" })).toBeEnabled();
    expect(within(box).getByText(/enlace de activación al correo del socio/)).toBeInTheDocument();
    expect(within(box).queryByRole("button", { name: "Reenviar invitación" })).not.toBeInTheDocument();
  });

  it("«Invitación enviada»: ofrece «Reenviar invitación» y no «Crear»", async () => {
    setup({ [`GET ${ACCOUNT}`]: status("invited") });
    const box = await region();

    expect(await within(box).findByText("Invitación enviada")).toBeInTheDocument();
    expect(within(box).getByRole("button", { name: "Reenviar invitación" })).toBeEnabled();
    expect(within(box).queryByRole("button", { name: "Crear acceso al portal" })).not.toBeInTheDocument();
  });

  it("«Activo»: sin acciones", async () => {
    setup({ [`GET ${ACCOUNT}`]: status("active") });
    const box = await region();

    expect(await within(box).findByText("Activo")).toBeInTheDocument();
    expect(within(box).queryByRole("button")).not.toBeInTheDocument();
  });

  it("«Bloqueado»: lo dice con texto y manda a Usuarios para desbloquear, sin acciones propias", async () => {
    setup({ [`GET ${ACCOUNT}`]: status("locked") });
    const box = await region();

    expect(await within(box).findByText("Bloqueado")).toBeInTheDocument();
    expect(within(box).getByText(/Sistema › Usuarios/)).toBeInTheDocument();
    expect(within(box).queryByRole("button")).not.toBeInTheDocument();
  });

  it("un error de lectura dice qué pasó y ofrece «Reintentar»", async () => {
    const { mock, user } = setup({ [`GET ${ACCOUNT}`]: apiError(500, "internal_error") });

    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos consultar el acceso al portal");
    await user.click(screen.getByRole("button", { name: "Reintentar" }));

    await waitFor(() => {
      expect(mock.callsTo(`GET ${ACCOUNT}`).length).toBeGreaterThanOrEqual(2);
    });
  });

  it("no tiene violaciones de accesibilidad", async () => {
    const { container } = setup({ [`GET ${ACCOUNT}`]: status("invited") });
    await screen.findByText("Invitación enviada");

    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("PortalAccess · crear la cuenta", () => {
  it("con el correo enviado: un solo POST, avisa que salió por correo y NO ofrece ningún enlace", async () => {
    let state: Status = "none";
    const { mock, user } = setup({
      [`GET ${ACCOUNT}`]: () => status(state),
      [`POST ${ACCOUNT}`]: () => {
        state = "invited";
        return created(true);
      },
    });
    await user.click(await screen.findByRole("button", { name: "Crear acceso al portal" }));

    expect(await screen.findByText(/Invitación enviada por correo/)).toBeInTheDocument();
    expect(await screen.findByText("Invitación enviada")).toBeInTheDocument();
    expect(mock.callsTo(`POST ${ACCOUNT}`)).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Copiar" })).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue(LINK)).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain("token-secreto");
  });

  it("con el correo sin enviar: muestra el enlace una vez con «Copiar» y lo copia", async () => {
    const { user } = setup({ [`POST ${ACCOUNT}`]: created(false) });
    const writeText = vi.spyOn(navigator.clipboard, "writeText");
    await user.click(await screen.findByRole("button", { name: "Crear acceso al portal" }));

    expect(await screen.findByDisplayValue(LINK)).toHaveAttribute("readonly");
    expect(screen.getByText(/El correo no salió/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Copiar" }));

    expect(writeText).toHaveBeenCalledWith(LINK);
    expect(await screen.findByText("Enlace copiado.")).toBeInTheDocument();
  });

  it("«Listo» suelta el enlace de la pantalla y no se puede volver a ver", async () => {
    const { user } = setup({ [`POST ${ACCOUNT}`]: created(false) });
    await user.click(await screen.findByRole("button", { name: "Crear acceso al portal" }));
    await screen.findByDisplayValue(LINK);

    await user.click(screen.getByRole("button", { name: "Listo" }));

    expect(screen.queryByDisplayValue(LINK)).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain("token-secreto");
  });

  it("el enlace no queda en la caché de consultas ni de mutaciones, ni en el almacenamiento", async () => {
    const { user } = setup({ [`POST ${ACCOUNT}`]: created(false) });
    await user.click(await screen.findByRole("button", { name: "Crear acceso al portal" }));
    await screen.findByDisplayValue(LINK);

    expect(JSON.stringify(queryClient.getQueryCache().getAll().map((query) => query.state.data))).not.toContain("token-secreto");
    expect(JSON.stringify(queryClient.getMutationCache().getAll().map((mutation) => [mutation.state.data, mutation.state.variables]))).not.toContain("token-secreto");
    expect(JSON.stringify(Object.keys(localStorage).map((key) => localStorage.getItem(key)))).not.toContain("token-secreto");
    expect(JSON.stringify(Object.keys(sessionStorage).map((key) => sessionStorage.getItem(key)))).not.toContain("token-secreto");
  });

  it("el enlace se suelta al desmontar", async () => {
    const { user, unmount } = setup({ [`POST ${ACCOUNT}`]: created(false) });
    await user.click(await screen.findByRole("button", { name: "Crear acceso al portal" }));
    await screen.findByDisplayValue(LINK);

    unmount();

    expect(document.body.textContent).not.toContain("token-secreto");
    expect(JSON.stringify(queryClient.getMutationCache().getAll().map((mutation) => mutation.state.data))).not.toContain("token-secreto");
  });

  it("doble clic: un solo POST", async () => {
    const { mock, user } = setup({ [`POST ${ACCOUNT}`]: () => new Promise(() => undefined) as never });
    const button = await screen.findByRole("button", { name: "Crear acceso al portal" });

    await user.dblClick(button);

    expect(mock.callsTo(`POST ${ACCOUNT}`)).toHaveLength(1);
  });

  it.each([
    ["422", apiError(422, "validation_error", { field: "email" }), /no tiene correo registrado/],
    ["409", apiError(409, "conflict", { existing_id: USER_ID }), /ya tiene una cuenta de portal/],
    ["404", apiError(404, "member_not_found"), /ya no existe/],
    ["429", apiError(429, "rate_limited", {}, { "Retry-After": "30" }), /Espera 30 segundos/],
    ["500", apiError(500, "internal_error"), /No pudimos crear el acceso/],
  ])("el error %s dice qué pasó y qué hacer, sin enlace", async (_name, reply, text) => {
    const { user } = setup({ [`POST ${ACCOUNT}`]: reply });
    await user.click(await screen.findByRole("button", { name: "Crear acceso al portal" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(text);
    expect(screen.queryByRole("button", { name: "Copiar" })).not.toBeInTheDocument();
  });
});

describe("PortalAccess · reenviar la invitación", () => {
  it("con el correo enviado: POST al usuario de la cuenta y sin enlace", async () => {
    const { mock, user } = setup({ [`GET ${ACCOUNT}`]: status("invited"), [`POST ${RESEND}`]: resent(true) });
    await user.click(await screen.findByRole("button", { name: "Reenviar invitación" }));

    expect(await screen.findByText(/Invitación reenviada por correo/)).toBeInTheDocument();
    expect(mock.callsTo(`POST ${RESEND}`)).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Copiar" })).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain("token-secreto");
  });

  it("con el correo sin enviar: ofrece el enlace para copiar, una vez", async () => {
    const { user } = setup({ [`GET ${ACCOUNT}`]: status("invited"), [`POST ${RESEND}`]: resent(false) });
    await user.click(await screen.findByRole("button", { name: "Reenviar invitación" }));

    expect(await screen.findByDisplayValue(LINK)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copiar" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Listo" }));
    expect(screen.queryByDisplayValue(LINK)).not.toBeInTheDocument();
  });

  it("un error del api se explica en una alerta", async () => {
    const { user } = setup({ [`GET ${ACCOUNT}`]: status("invited"), [`POST ${RESEND}`]: apiError(409, "user_not_eligible") });
    await user.click(await screen.findByRole("button", { name: "Reenviar invitación" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/ya no está pendiente de activar/);
  });
});
