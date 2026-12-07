// S10-F4 · US-192 (Portal_Datos.html, «Cambiar contraseña»): POST /me/password (alias socio de /auth/me/password, S10-D27).
// - Contraseña actual, nueva (12 a 128, distinta de la actual) y su repetición; el cuerpo lleva solo `current_password` y `new_password`.
// - El 200 trae un access nuevo (el api revocó las otras sesiones): entra a la sesión y se avisa; los campos se vacían.
// - 422 bajo su campo, 429 con la espera (explicado), 5xx y red en palabras de la pantalla; un envío a la vez.
import { cleanup, screen, waitFor } from "@testing-library/react";
import { axe } from "vitest-axe";
import { getAccessToken, resetSessionForTests } from "../../../core/auth/session";
import { apiError, PASSWORD_PATH, renderPortal } from "../../../test/portal";
import type { MockHandler } from "../../../test/server";
import { signInAs } from "../../../test/session";
import { PasswordForm } from "./PasswordForm";

const KEY = `POST ${PASSWORD_PATH}`;
const CURRENT = "Clave-inicial-2026";
const NEXT = "Clave-nueva-segura-2026";
const OK = {
  status: 200,
  body: { access_token: "access-nuevo", token_type: "bearer", expires_in: 900 },
} as const;

function setup(reply: MockHandler = OK, onDone?: () => void) {
  signInAs("member", { memberId: "m-1" });
  return renderPortal(<PasswordForm {...(onDone ? { onChanged: onDone } : {})} />, {
    route: "/mi/datos",
    handlers: { [KEY]: reply },
  });
}

const current = () => screen.getByLabelText(/^Contraseña actual/);
const next = () => screen.getByLabelText(/^Contraseña nueva/);
const again = () => screen.getByLabelText(/^Repite la contraseña nueva/);
const send = () => screen.getByRole("button", { name: "Cambiar contraseña" });

async function fill(user: ReturnType<typeof setup>["user"], values = { c: CURRENT, n: NEXT, r: NEXT }) {
  await user.type(current(), values.c);
  await user.type(next(), values.n);
  await user.type(again(), values.r);
}

afterEach(() => {
  cleanup();
  resetSessionForTests();
  vi.unstubAllGlobals();
});

describe("PasswordForm · envío", () => {
  it("manda solo la actual y la nueva, deja el access nuevo en la sesión y vacía los campos", async () => {
    const done = vi.fn();
    const { user, mock } = setup(OK, done);

    await fill(user);
    await user.click(send());

    await waitFor(() => {
      expect(mock.callsTo(KEY)).toHaveLength(1);
    });
    expect(mock.callsTo(KEY)[0]?.body).toEqual({
      current_password: CURRENT,
      new_password: NEXT,
    });
    expect(await screen.findByText(/Cambiaste tu contraseña/)).toBeInTheDocument();
    expect(getAccessToken()).toBe("access-nuevo");
    expect(current()).toHaveValue("");
    expect(next()).toHaveValue("");
    expect(done).toHaveBeenCalledTimes(1);
  });

  it("el aviso de éxito dice que se cerraron las otras sesiones", async () => {
    const { user } = setup();

    await fill(user);
    await user.click(send());

    expect(await screen.findByText(/cerramos tus otras sesiones/i)).toBeInTheDocument();
  });

  it("un doble clic manda una sola petición", async () => {
    const { user, mock } = setup();

    await fill(user);
    await user.dblClick(send());

    await waitFor(() => {
      expect(mock.callsTo(KEY)).toHaveLength(1);
    });
  });
});

describe("PasswordForm · validación del lado del cliente", () => {
  it("las dos contraseñas deben coincidir y no se envía nada", async () => {
    const { user, mock } = setup();

    await fill(user, { c: CURRENT, n: NEXT, r: "otra-clave-distinta" });
    await user.click(send());

    expect(await screen.findByText(/Las contraseñas no coinciden/)).toBeInTheDocument();
    expect(mock.callsTo(KEY)).toHaveLength(0);
  });

  it("la nueva necesita 12 caracteres y ser distinta de la actual", async () => {
    const { user, mock } = setup();

    await fill(user, { c: CURRENT, n: "corta", r: "corta" });
    await user.click(send());
    expect(await screen.findByText(/al menos 12 caracteres/)).toBeInTheDocument();

    await user.clear(next());
    await user.clear(again());
    await user.type(next(), CURRENT);
    await user.type(again(), CURRENT);
    await user.click(send());
    expect(await screen.findByText(/distinta de la actual/)).toBeInTheDocument();
    expect(mock.callsTo(KEY)).toHaveLength(0);
  });
});

describe("PasswordForm · errores del api", () => {
  it("un 422 de `current_password` se marca bajo ese campo, sin el texto del api", async () => {
    const { user } = setup({
      status: 422,
      body: { error: { code: "validation_error", message: "Texto del api.", field: "current_password" } },
    });

    await fill(user);
    await user.click(send());

    expect(await screen.findByText(/La contraseña actual no es correcta/)).toBeInTheDocument();
    expect(current()).toHaveAttribute("aria-invalid", "true");
    expect(screen.queryByText("Texto del api.")).not.toBeInTheDocument();
  });

  it("un 422 de `new_password` pone un motivo propio (no el texto del api) bajo la contraseña nueva", async () => {
    const { user } = setup({
      status: 422,
      body: { error: { code: "weak_password", message: "Esa contraseña es muy común.", field: "new_password" } },
    });

    await fill(user);
    await user.click(send());

    expect(await screen.findByText(/Esa contraseña no se acepta/)).toBeInTheDocument();
    expect(next()).toHaveAttribute("aria-invalid", "true");
  });

  it("un 429 se explica: hubo demasiados cambios y cuánto esperar", async () => {
    const { user } = setup(apiError(429, "rate_limited", { "Retry-After": "45" }));

    await fill(user);
    await user.click(send());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/muchos intentos/i);
    expect(alert).toHaveTextContent(/45 segundos/);
    expect(current()).toHaveValue(CURRENT);
  });

  it("un 429 sin Retry-After dice «un momento»", async () => {
    const { user } = setup(apiError(429, "rate_limited"));

    await fill(user);
    await user.click(send());

    expect(await screen.findByRole("alert")).toHaveTextContent(/un momento/);
  });

  it("un 500 dice qué hacer y conserva lo escrito", async () => {
    const { user } = setup(apiError(500, "internal_error"));

    await fill(user);
    await user.click(send());

    expect(await screen.findByRole("alert")).toHaveTextContent(/No pudimos cambiar tu contraseña/);
    expect(next()).toHaveValue(NEXT);
  });
});

describe("PasswordForm · accesibilidad", () => {
  it("tiene etiquetas, la política a la vista y ninguna violación de axe", async () => {
    const { container } = setup();

    expect(screen.getByText(/Entre 12 y 128 caracteres/)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });
});
