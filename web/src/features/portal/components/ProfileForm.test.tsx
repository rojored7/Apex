// S10-F4 · US-192 (Portal_Datos.html, «Mis datos»): el socio corrige SOLO teléfono, correo y contacto de emergencia (PATCH /me, 204).
// - Tres campos editables: Teléfono, Correo y el grupo «Contacto de emergencia» (nombre, teléfono y parentesco). Nombre, documento y fecha de nacimiento
//   son de solo lectura con «Para corregirlos, acércate a recepción»; el documento llega enmascarado y se muestra tal cual.
// - El contacto de emergencia REEMPLAZA al anterior en el api (S10-D84): cuando viaja, viaja entero (nombre, teléfono y parentesco).
// - Tras el 204 se invalida y se vuelve a pedir GET /me (el api no devuelve nada); el aviso dice que el correo de acceso no cambia.
// - Carga con estado anunciado, error con Reintentar, 422 bajo su campo, 429, 503 y accesibilidad. Los datos no se quedan en la caché al salir.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { axe } from "vitest-axe";
import {
  apiError,
  meProfile,
  PROFILE_PATH,
  renderPortal,
  type PortalHandlers,
} from "../../../test/portal";
import { ProfileForm } from "./ProfileForm";

const GET_KEY = `GET ${PROFILE_PATH}`;
const PATCH_KEY = `PATCH ${PROFILE_PATH}`;

function setup(extra: PortalHandlers = {}, profile = meProfile()) {
  return renderPortal(<ProfileForm />, {
    route: "/mi/datos",
    handlers: {
      [GET_KEY]: { status: 200, body: profile },
      [PATCH_KEY]: { status: 204 },
      ...extra,
    },
  });
}

const phone = () => screen.getByLabelText(/^Teléfono \(WhatsApp\)/);
const email = () => screen.getByLabelText(/^Correo/);
const contact = () => screen.getByRole("group", { name: "Contacto de emergencia" });
const save = () => screen.getByRole("button", { name: "Guardar" });
const ready = () => screen.findByRole("form", { name: "Mis datos" });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ProfileForm · qué se edita y qué no", () => {
  it("muestra los tres campos editables con lo que dice el api", async () => {
    setup();
    await ready();

    expect(phone()).toHaveValue("3105550221");
    expect(email()).toHaveValue("laura@correo.com");
    expect(within(contact()).getByLabelText("Nombre")).toHaveValue("Marta Gómez");
    expect(within(contact()).getByLabelText("Teléfono")).toHaveValue("3115550008");
    expect(within(contact()).getByLabelText("Parentesco")).toHaveValue("madre");
  });

  it("no ofrece ningún otro campo: nombre, documento y fecha de nacimiento no se editan", async () => {
    setup();
    const form = await ready();

    const names = within(form)
      .getAllByRole("textbox")
      .map((box) => box.getAttribute("name"));
    expect(names).toEqual([
      "phone",
      "email",
      "contactName",
      "contactPhone",
      "contactRelationship",
    ]);
    expect(screen.queryByLabelText(/documento/i)).not.toBeInTheDocument();
  });

  it("los datos fijos se muestran como texto, con el documento enmascarado y cómo corregirlos", async () => {
    setup();
    await ready();

    const fixed = screen.getByRole("region", { name: "Datos que no se cambian aquí" });
    expect(within(fixed).getByText("Laura Gómez")).toBeInTheDocument();
    expect(within(fixed).getByText("CC •••• 4321")).toBeInTheDocument();
    expect(within(fixed).getByText("17 may 1994")).toBeInTheDocument();
    expect(
      within(fixed).getByText("Para corregirlos, acércate a recepción."),
    ).toBeInTheDocument();
  });

  it("avisa que el correo de acceso no cambia", async () => {
    setup();
    await ready();

    expect(
      screen.getByText(/El correo con el que entras a APEX no cambia/),
    ).toBeInTheDocument();
  });

  it("sin documento ni fecha de nacimiento dice «Sin registrar» y no inventa nada", async () => {
    setup({}, meProfile({ document: null, birth_date: null, phone: null, email: null, emergency_contact: null }));
    await ready();

    expect(screen.getAllByText("Sin registrar").length).toBeGreaterThanOrEqual(2);
    expect(phone()).toHaveValue("");
    expect(within(contact()).getByLabelText("Nombre")).toHaveValue("");
  });
});

describe("ProfileForm · guardar", () => {
  it("«Guardar» está deshabilitado mientras no cambie nada", async () => {
    setup();
    await ready();

    expect(save()).toBeDisabled();
  });

  it("cambiar el teléfono manda solo el teléfono, y tras el 204 vuelve a pedir GET /me", async () => {
    const { user, mock } = setup();
    await ready();
    expect(mock.callsTo(GET_KEY)).toHaveLength(1);

    await user.clear(phone());
    await user.type(phone(), "310 555 9988");
    await user.click(save());

    await waitFor(() => {
      expect(mock.callsTo(PATCH_KEY)).toHaveLength(1);
    });
    expect(mock.callsTo(PATCH_KEY)[0]?.body).toEqual({ phone: "310 555 9988" });
    await waitFor(() => {
      expect(mock.callsTo(GET_KEY)).toHaveLength(2);
    });
    expect(
      await screen.findByText("Guardamos tus datos."),
    ).toBeInTheDocument();
  });

  it("el contacto de emergencia viaja SIEMPRE entero, aunque solo cambie el parentesco", async () => {
    const { user, mock } = setup();
    await ready();

    const relationship = within(contact()).getByLabelText("Parentesco");
    await user.clear(relationship);
    await user.type(relationship, "mamá");
    await user.click(save());

    await waitFor(() => {
      expect(mock.callsTo(PATCH_KEY)).toHaveLength(1);
    });
    expect(mock.callsTo(PATCH_KEY)[0]?.body).toEqual({
      emergency_contact: {
        name: "Marta Gómez",
        phone: "3115550008",
        relationship: "mamá",
      },
    });
  });

  it("si solo cambia el teléfono del socio, el contacto de emergencia ni se manda", async () => {
    const { user, mock } = setup();
    await ready();

    await user.clear(email());
    await user.type(email(), "  nuevo@correo.com ");
    await user.click(save());

    await waitFor(() => {
      expect(mock.callsTo(PATCH_KEY)).toHaveLength(1);
    });
    expect(mock.callsTo(PATCH_KEY)[0]?.body).toEqual({ email: "nuevo@correo.com" });
  });

  it("vaciar el parentesco manda `relationship: null` y el nombre y el teléfono del contacto", async () => {
    const { user, mock } = setup();
    await ready();

    await user.clear(within(contact()).getByLabelText("Parentesco"));
    await user.click(save());

    await waitFor(() => {
      expect(mock.callsTo(PATCH_KEY)).toHaveLength(1);
    });
    expect(mock.callsTo(PATCH_KEY)[0]?.body).toEqual({
      emergency_contact: { name: "Marta Gómez", phone: "3115550008", relationship: null },
    });
  });

  it("un doble clic manda una sola petición", async () => {
    const { user, mock } = setup();
    await ready();

    await user.clear(phone());
    await user.type(phone(), "3109998877");
    await user.dblClick(save());

    await waitFor(() => {
      expect(mock.callsTo(PATCH_KEY)).toHaveLength(1);
    });
  });
});

describe("ProfileForm · cambios que no cambian nada", () => {
  it("un espacio sobrante al final no es un cambio: no se envía nada y «Guardar» vuelve a quedar apagado", async () => {
    const { user, mock } = setup();
    await ready();

    await user.type(within(contact()).getByLabelText("Parentesco"), " ");
    await user.click(save());

    await waitFor(() => {
      expect(save()).toBeDisabled();
    });
    expect(mock.callsTo(PATCH_KEY)).toHaveLength(0);
  });
});

describe("ProfileForm · validación del lado del cliente", () => {
  it("un teléfono y un correo inválidos se explican bajo su campo y no se envía nada", async () => {
    const { user, mock } = setup();
    await ready();

    await user.clear(phone());
    await user.type(phone(), "abc");
    await user.clear(email());
    await user.type(email(), "sin-arroba");
    await user.click(save());

    expect(await screen.findByText(/Escribe un teléfono válido/)).toBeInTheDocument();
    expect(screen.getByText(/Escribe un correo válido/)).toBeInTheDocument();
    expect(mock.callsTo(PATCH_KEY)).toHaveLength(0);
  });

  it("un contacto a medias pide el nombre y el teléfono", async () => {
    const { user, mock } = setup();
    await ready();

    await user.clear(within(contact()).getByLabelText("Nombre"));
    await user.click(save());

    expect(
      await screen.findByText("Escribe el nombre de tu contacto de emergencia."),
    ).toBeInTheDocument();
    expect(mock.callsTo(PATCH_KEY)).toHaveLength(0);
  });

  it("vaciar los tres campos del contacto lo borra (`emergency_contact: null`)", async () => {
    const { user, mock } = setup();
    await ready();

    await user.clear(within(contact()).getByLabelText("Nombre"));
    await user.clear(within(contact()).getByLabelText("Teléfono"));
    await user.clear(within(contact()).getByLabelText("Parentesco"));
    await user.click(save());

    await waitFor(() => {
      expect(mock.callsTo(PATCH_KEY)).toHaveLength(1);
    });
    expect(mock.callsTo(PATCH_KEY)[0]?.body).toEqual({ emergency_contact: null });
  });
});

describe("ProfileForm · errores del api", () => {
  async function failWith(reply: ReturnType<typeof apiError>) {
    const view = setup({ [PATCH_KEY]: reply });
    await ready();
    await view.user.clear(phone());
    await view.user.type(phone(), "3109998877");
    await view.user.click(save());
    return view;
  }

  it("un 422 con `field: phone` se marca bajo el teléfono, sin el texto del api", async () => {
    await failWith({
      status: 422,
      body: { error: { code: "validation_error", message: "Texto del api.", field: "phone" } },
    });

    const alert = await screen.findByText(/El servidor no aceptó el teléfono/);
    expect(alert).toBeInTheDocument();
    expect(screen.queryByText("Texto del api.")).not.toBeInTheDocument();
    expect(phone()).toHaveAttribute("aria-invalid", "true");
  });

  it("un 429 dice cuánto esperar", async () => {
    await failWith(apiError(429, "rate_limited", { "Retry-After": "30" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/Espera 30 segundos/);
  });

  it("un 503 del custodio de llaves se explica y los datos escritos se conservan", async () => {
    await failWith(apiError(503, "crypto_unavailable"));

    expect(await screen.findByRole("alert")).toHaveTextContent(/cifrados/);
    expect(phone()).toHaveValue("3109998877");
  });

  it("un 409 se explica en palabras de la pantalla", async () => {
    await failWith(apiError(409, "member_deleted"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/recepción/);
  });
});

describe("ProfileForm · lectura", () => {
  it("mientras carga anuncia «Cargando tus datos…»", () => {
    setup({ [GET_KEY]: () => new Promise(() => undefined) as never });

    expect(screen.getByRole("status")).toHaveTextContent("Cargando tus datos…");
  });

  it("un 403 dice que la cuenta no es de un socio", async () => {
    setup({ [GET_KEY]: apiError(403, "forbidden") });

    expect(await screen.findByRole("alert")).toHaveTextContent(/perfil de socio/);
  });

  it("un fallo ofrece «Reintentar» y lo vuelve a pedir", async () => {
    let calls = 0;
    const { user, mock } = setup({
      [GET_KEY]: () => {
        calls += 1;
        return calls === 1 ? apiError(500, "internal_error") : { status: 200, body: meProfile() };
      },
    });

    await user.click(await screen.findByRole("button", { name: "Reintentar" }));

    await ready();
    expect(mock.callsTo(GET_KEY)).toHaveLength(2);
  });

  it("al desmontar no deja los datos en la caché (gcTime 0)", async () => {
    const { queryClient, unmount } = setup();
    await ready();
    expect(queryClient.getQueryCache().findAll().length).toBeGreaterThan(0);

    unmount();

    await waitFor(() => {
      expect(queryClient.getQueryCache().findAll()).toHaveLength(0);
    });
  });

  it("no tiene violaciones de accesibilidad", async () => {
    const { container } = setup();
    await ready();

    expect(await axe(container)).toHaveNoViolations();
  });
});
